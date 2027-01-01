from django.contrib import messages
from django.db.models import Q, Sum
from django.core.paginator import Paginator
from uuid import uuid4
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.crud import apply_search, delete_with_audit, render_list, save_form_with_audit
from apps.core import store_expenses, store_treasury
from .scope import available_categories, expenses
from django.core.exceptions import PermissionDenied
from apps.core.tables import Column, choice_filter
from apps.core.utils import parse_date
from apps.stores.selectors import get_active_store

from .forms import EXPENSE_FIELDS, ExpenseCategoryForm, ExpenseForm
from .models import Expense, ExpenseCategory


def _allows(request, route):
    scope = getattr(request, "expense_scope", None)
    return scope is None or store_expenses.visible(request.user, scope, "expenses:" + route)


@store_expenses.access
def expense_list(request):
    qs = expenses(request).select_related("category", "store", "created_by", "funding_request__fund_entry__source", "funding_request__drawer_event__shift__terminal")
    branch = getattr(request, "expense_branch", None)
    qs = apply_search(qs, request.GET.get("q"), ["payee", "description", "category__name"])
    category = request.GET.get("category")
    if category:
        if (len(request.GET.getlist("category")) != 1 or not category.isascii()
                or not category.isdecimal() or len(category) > 19 or int(category) >= 2**63
                or not available_categories(branch).filter(pk=category).exists()):
            raise PermissionDenied
        qs = qs.filter(category_id=category)
    status = request.GET.get("status", "")
    if status:
        if len(request.GET.getlist("status")) != 1 or status not in Expense.PaymentStatus.values:
            raise PermissionDenied
        qs = qs.filter(funding_request__isnull=status == Expense.PaymentStatus.RECORDED_ONLY)
    start, end = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    if start:
        qs = qs.filter(expense_date__gte=start)
    if end:
        qs = qs.filter(expense_date__lte=end)
    total = qs.aggregate(t=Sum("amount"))["t"] or 0
    store = branch or get_active_store(request.user)
    symbol = store.currency_symbol if store else "\u20b1"
    controlled = store_treasury.controls_expenses(branch)
    from apps.stores.business_workspace_session import current_workspace
    scope = current_workspace(request.user, request.session) if controlled else None
    if store_expenses.enabled():
        request_route = "expenses:request_list"
        new_request = controlled and store_expenses.visible(request.user, scope, "expenses:request_submit")
        can_view_requests = controlled and store_expenses.visible(request.user, scope, request_route)
    else:
        # Preserve existing Treasury-only installations before the reviewed Expenses rollout.
        request_route = "treasury:expense_list"
        new_request = controlled and store_treasury.allowed(request.user, scope, "expenses", "request")
        can_view_requests = controlled and store_treasury.allowed(request.user, scope, "expenses")
    toolbar = [{"url": "expenses:category_list", "icon": "fa-tags", "label": "Categories"}] if _allows(request, "category_list") else []
    if can_view_requests:
        toolbar.append({"url": request_route, "icon": "fa-file-invoice-dollar", "label": "Expense requests"})
    return render_list(
        request, qs, title="Expenses", icon="fa-wallet", search_placeholder="Search payee, description or category",
        subtitle="Paid: linked to a Treasury or POS drawer payment. Recorded only: no linked payment.",
        date_filters=True, date_from=request.GET.get("from", ""), date_to=request.GET.get("to", ""),
        summary=[("Total in this view", f"{symbol}{total:,.2f}")],
        create_url=(reverse(request_route) + "#submit-request" if new_request else None) if controlled else (
            reverse("expenses:expense_create") if _allows(request, "expense_create") else None),
        create_label="Request expense" if controlled else "Add expense",
        toolbar=toolbar,
        filters=[choice_filter(request, "category", "All categories", available_categories(branch).values_list("pk", "name")),
                 choice_filter(request, "status", "All statuses", Expense.PaymentStatus.choices)],
        columns=[Column("Date", "expense_date", "date"), Column("Category", "category.name", "badge"),
                 Column("Payee", "payee"), Column("Description", "description"), Column("Store", "store.name"),
                 Column("Funding source", "funding_source"), Column("Status", "payment_status", "status_label"),
                 Column("Amount", "amount", "money", "end")],
        actions=[item for item in [{"label": "Receipt", "url": "expenses:expense_receipt", "icon": "fa-paperclip", "when": "receipt",
                  "class": "btn-outline-secondary"},
                 {"label": "Edit", "url": "expenses:expense_edit", "icon": "fa-pen", "when": "can_edit"},
                 {"label": "Delete", "url": "expenses:expense_delete", "icon": "fa-trash", "post": True, "when": "can_edit",
                  "workspace_revision": getattr(request, "expense_revision", None),
                  "class": "btn-outline-danger", "confirm": "Delete this expense record?"}] if _allows(request, item["url"].split(":")[1])],
        empty_text="No expenses recorded.",
    )


def _save_expense(request, expense):
    if expense and hasattr(expense, "funding_request"):
        raise PermissionDenied("A posted treasury expense is immutable.")
    from apps.audit_logs import services as audit

    old = audit.snapshot(expense, EXPENSE_FIELDS) if expense else {}
    form = ExpenseForm(request.POST or None, request.FILES or None, instance=expense, user=request.user,
                       branch=getattr(request, "expense_branch", None))
    if request.method == "POST" and form.is_valid():
        if not expense:
            form.instance.created_by = request.user
        obj = save_form_with_audit(request, form, module="expenses", fields=EXPENSE_FIELDS, old=old, label="Expense")
        messages.success(request, "Expense saved.")
        return redirect("expenses:expense_list")

    return render(request, "form_page.html", {
        "expense_revision": getattr(request, "expense_revision", None),
        "form": form, "title": "Edit expense" if expense else "Add expense", "back_url": reverse("expenses:expense_list")})


@store_expenses.access
def expense_create(request):
    if store_treasury.controls_expenses(getattr(request, "expense_branch", None)):
        if request.method != "GET":
            raise PermissionDenied("Submit an expense request through Expenses.")
        return redirect("expenses:request_list" if store_expenses.enabled() else "treasury:expense_list")
    return _save_expense(request, None)


@store_expenses.access
def request_list(request):
    """Operational history: own requests by default, never funding-account access."""
    from apps.treasury.models import ExpenseRequest
    scope = getattr(request, "expense_scope", None)
    if not store_expenses.requests_available(scope):
        raise PermissionDenied
    branch = request.expense_branch
    wide = store_expenses.branch_requests_visible(request.user, scope)
    rows = ExpenseRequest.objects.filter(store=branch, category__business_entity_id=scope.business_id)
    if not wide:
        rows = rows.filter(requested_by=request.user)
    totals = {item["status"]: item["amount"] for item in rows.order_by().values("status").annotate(amount=Sum("amount"))}
    status = request.GET.get("status", "")
    if status not in ExpenseRequest.Status.values:
        status = ""
    query = request.GET.get("q", "").strip()[:100]
    if status:
        rows = rows.filter(status=status)
    if query:
        rows = rows.filter(Q(payee__icontains=query) | Q(description__icontains=query) | Q(category__name__icontains=query))
    rows = Paginator(rows.select_related("category", "requested_by", "reviewed_by"), 30).get_page(request.GET.get("page"))
    can_submit = store_expenses.visible(request.user, scope, "expenses:request_submit")
    return render(request, "expenses/requests.html", {
        "branch": branch, "revision": scope.revision, "rows": rows, "wide": wide,
        "summary": [(label, totals.get(value, 0)) for value, label in ExpenseRequest.Status.choices if value != "rejected"],
        "status": status, "statuses": ExpenseRequest.Status.choices, "q": query, "can_submit": can_submit,
        "categories": available_categories(branch).filter(is_active=True) if can_submit else [],
        "category_url": reverse("expenses:category_list") if _allows(request, "category_list") else "",
        "request_key": uuid4(), "request_action": reverse("expenses:request_submit"),
        "can_finance": store_treasury.allowed(request.user, scope, "expenses"),
    })


@store_expenses.access
@require_POST
def request_submit(request):
    from apps.treasury.forms import ExpenseRequestForm
    from apps.treasury import services
    scope = getattr(request, "expense_scope", None)
    if not store_expenses.requests_available(scope) or request.GET or request.FILES:
        raise PermissionDenied
    form = ExpenseRequestForm(request.POST)
    if set(request.POST) - set(form.fields) - {"csrfmiddlewaretoken", "workspace_revision"}:
        raise PermissionDenied
    if not form.is_valid():
        messages.error(request, "; ".join(str(error) for errors in form.errors.values() for error in errors))
    else:
        data = form.cleaned_data
        try:
            services.request_expense(scope, request.user, key=data["key"], category_id=data["category"],
                                     amount=data["amount"], payee=data["payee"], description=data["description"])
        except services.TreasuryError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Expense request submitted for approval. No funds were deducted.")
    return redirect("expenses:request_list")


@store_expenses.access
def expense_edit(request, pk):
    return _save_expense(request, get_object_or_404(expenses(request), pk=pk))


@store_expenses.access
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(expenses(request), pk=pk)
    if hasattr(expense, "funding_request"):
        raise PermissionDenied("A posted treasury expense is immutable.")
    delete_with_audit(request, expense, module="expenses", label="Expense", fields=EXPENSE_FIELDS)
    return redirect("expenses:expense_list")


@store_expenses.access
def expense_receipt(request, pk):
    expense = get_object_or_404(expenses(request), pk=pk)
    if not expense.receipt:
        raise Http404("No receipt attached.")
    return FileResponse(expense.receipt.open("rb"), as_attachment=False)


def _can_manage_categories(request, route):
    if hasattr(request, "expense_scope"):
        return _allows(request, route)
    from apps.accounts.business_access import business_administration_role
    branch = getattr(request, "expense_branch", None)
    return branch is None or business_administration_role(request.user, branch.business_entity_id) in {
        "owner", "administrator",
    }


@store_expenses.access
def category_list(request):
    categories = available_categories(getattr(request, "expense_branch", None))
    create = _can_manage_categories(request, "category_create")
    edit = _can_manage_categories(request, "category_edit")
    return render_list(
        request, apply_search(categories, request.GET.get("q"), ["name"]),
        title="Expense categories", icon="fa-tags", search_placeholder="Search categories",
        create_url=reverse("expenses:category_create") if create else None, create_label="Add category",
        columns=[Column("Category", "name"), Column("Status", "is_active", "bool")],
        actions=[{"label": "Edit", "url": "expenses:category_edit", "icon": "fa-pen"}] if edit else [],
        empty_text="No expense categories found.",
    )


def _category_form(request, pk=None):
    from django.db import IntegrityError, transaction
    from apps.audit_logs import services as audit

    if not _can_manage_categories(request, "category_edit" if pk is not None else "category_create"):
        raise PermissionDenied
    branch = getattr(request, "expense_branch", None)
    obj = (get_object_or_404(available_categories(branch), pk=pk) if pk is not None
           else ExpenseCategory(business_entity_id=getattr(branch, "business_entity_id", None)))
    fields = ["name", "is_active", "business_entity_id"]
    old = audit.snapshot(obj, fields) if obj.pk else {}
    form = ExpenseCategoryForm(request.POST if request.method == "POST" else None, instance=obj)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                save_form_with_audit(request, form, module="expenses", fields=fields, old=old,
                                     label="Expense category")
        except IntegrityError:
            if not available_categories(branch).filter(name__iexact=obj.name).exclude(pk=pk).exists():
                raise
            form.add_error("name", "This business already has a category with that name.")
        else:
            messages.success(request, "Expense category saved.")
            return redirect("expenses:category_list")
    return render(request, "form_page.html", {
        "expense_revision": getattr(request, "expense_revision", None), "form": form,
        "title": "Edit expense category" if pk is not None else "Add expense category",
        "back_url": reverse("expenses:category_list"),
    })


@store_expenses.access
def category_create(request):
    return _category_form(request)


@store_expenses.access
def category_edit(request, pk):
    return _category_form(request, pk)
