from django.contrib import messages
from django.db.models import Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.crud import apply_search, delete_with_audit, model_form_view, render_list
from apps.core.decorators import access_required
from apps.core.scope import scope_store
from apps.core.tables import Column, choice_filter
from apps.core.utils import parse_date
from apps.stores.selectors import get_active_store

from .forms import EXPENSE_FIELDS, ExpenseCategoryForm, ExpenseForm
from .models import Expense, ExpenseCategory

MANAGE = "accounts.manage_expenses"


@access_required(MANAGE)
def expense_list(request):
    qs = scope_store(Expense.objects.select_related("category", "store", "created_by"), request.user, "store")
    qs = apply_search(qs, request.GET.get("q"), ["payee", "description", "category__name"])
    if request.GET.get("category"):
        qs = qs.filter(category_id=request.GET["category"])
    start, end = parse_date(request.GET.get("from", "")), parse_date(request.GET.get("to", ""))
    if start:
        qs = qs.filter(expense_date__gte=start)
    if end:
        qs = qs.filter(expense_date__lte=end)
    total = qs.aggregate(t=Sum("amount"))["t"] or 0
    store = get_active_store(request.user)
    symbol = store.currency_symbol if store else "\u20b1"
    return render_list(
        request, qs, title="Expenses", icon="fa-wallet", search_placeholder="Search payee, description or category",
        date_filters=True, date_from=request.GET.get("from", ""), date_to=request.GET.get("to", ""),
        summary=[("Total in this view", f"{symbol}{total:,.2f}")],
        create_url=reverse("expenses:expense_create"), create_label="Add expense",
        toolbar=[{"url": "expenses:category_list", "icon": "fa-tags", "label": "Categories"}],
        filters=[choice_filter(request, "category", "All categories", ExpenseCategory.objects.values_list("pk", "name"))],
        columns=[Column("Date", "expense_date", "date"), Column("Category", "category.name", "badge"),
                 Column("Payee", "payee"), Column("Description", "description"), Column("Store", "store.name"),
                 Column("Amount", "amount", "money", "end")],
        actions=[{"label": "Receipt", "url": "expenses:expense_receipt", "icon": "fa-paperclip", "when": "receipt",
                  "class": "btn-outline-secondary"},
                 {"label": "Edit", "url": "expenses:expense_edit", "icon": "fa-pen"},
                 {"label": "Delete", "url": "expenses:expense_delete", "icon": "fa-trash", "post": True,
                  "class": "btn-outline-danger", "confirm": "Delete this expense record?"}],
        empty_text="No expenses recorded.",
    )


def _save_expense(request, expense):
    from apps.core.crud import save_form_with_audit
    from apps.audit_logs import services as audit

    old = audit.snapshot(expense, EXPENSE_FIELDS) if expense else {}
    form = ExpenseForm(request.POST or None, request.FILES or None, instance=expense, user=request.user)
    if request.method == "POST" and form.is_valid():
        if not expense:
            form.instance.created_by = request.user
        obj = save_form_with_audit(request, form, module="expenses", fields=EXPENSE_FIELDS, old=old, label="Expense")
        messages.success(request, "Expense saved.")
        return redirect("expenses:expense_list")
    from django.shortcuts import render

    return render(request, "form_page.html", {
        "form": form, "title": "Edit expense" if expense else "Add expense", "back_url": reverse("expenses:expense_list")})


@access_required(MANAGE)
def expense_create(request):
    return _save_expense(request, None)


@access_required(MANAGE)
def expense_edit(request, pk):
    return _save_expense(request, get_object_or_404(scope_store(Expense.objects.all(), request.user, "store"), pk=pk))


@access_required(MANAGE)
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(scope_store(Expense.objects.all(), request.user, "store"), pk=pk)
    delete_with_audit(request, expense, module="expenses", label="Expense", fields=EXPENSE_FIELDS)
    return redirect("expenses:expense_list")


@access_required(MANAGE)
def expense_receipt(request, pk):
    expense = get_object_or_404(scope_store(Expense.objects.all(), request.user, "store"), pk=pk)
    if not expense.receipt:
        raise Http404("No receipt attached.")
    return FileResponse(expense.receipt.open("rb"), as_attachment=False)


@access_required(MANAGE)
def category_list(request):
    return render_list(
        request, ExpenseCategory.objects.all(), title="Expense categories", icon="fa-tags", searchable=False,
        create_url=reverse("expenses:category_create"), create_label="Add category",
        columns=[Column("Category", "name"), Column("Status", "is_active", "bool")],
        actions=[{"label": "Edit", "url": "expenses:category_edit", "icon": "fa-pen"}],
        empty_text="No categories. Run: python manage.py seed_expense_categories",
    )


@access_required(MANAGE)
def category_create(request):
    return model_form_view(request, ExpenseCategoryForm, None, module="expenses", fields=["name", "is_active"],
                           label="Expense category", success_url=reverse("expenses:category_list"),
                           title="Add expense category", back_url=reverse("expenses:category_list"))


@access_required(MANAGE)
def category_edit(request, pk):
    obj = get_object_or_404(ExpenseCategory, pk=pk)
    return model_form_view(request, ExpenseCategoryForm, obj, module="expenses", fields=["name", "is_active"],
                           label="Expense category", success_url=reverse("expenses:category_list"),
                           title=f"Edit category: {obj.name}", back_url=reverse("expenses:category_list"))
