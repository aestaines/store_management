from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core import store_obligations as policy
from apps.customers.models import Customer
from apps.purchases.models import PurchasePayment
from apps.stores.models import Store
from apps.treasury.models import FundAccount, FundEntry
from . import forms, services



def branch(scope):
    return get_object_or_404(Store, pk=scope.branch_id, business_entity_id=scope.business_id, is_active=True)


def funding_accounts(store):
    accounts = list(FundAccount.objects.filter(store=store, is_active=True))
    for account in accounts:
        account.current_balance = account.balance
    return accounts


def context(request, scope, resource):
    return dict(branch=branch(scope), revision=scope.revision, resource=resource,
        tabs=[(key, label) for key, label in (("payables", "Accounts payable"), ("receivables", "Accounts receivable"))
              if policy.allowed(request.user, scope, key)])


def register_rows(request, rows, data, due_field, name_field, reference_field):
    today = timezone.localdate()
    open_rows = rows.filter(order_due__gt=0)
    buckets = [
        ("Not scheduled", Q(**{due_field + "__isnull": True})),
        ("Current", Q(**{due_field + "__gte": today})),
        ("1–30 days overdue", Q(**{due_field + "__lt": today, due_field + "__gte": today - timedelta(days=30)})),
        ("31–60 days overdue", Q(**{due_field + "__lt": today - timedelta(days=30), due_field + "__gte": today - timedelta(days=60)})),
        ("61–90 days overdue", Q(**{due_field + "__lt": today - timedelta(days=60), due_field + "__gte": today - timedelta(days=90)})),
        ("91+ days overdue", Q(**{due_field + "__lt": today - timedelta(days=90)})),
    ]
    totals = open_rows.aggregate(total=Sum("order_due"), **{f"b{i}": Sum("order_due", filter=query)
                                                         for i, (_, query) in enumerate(buckets)})
    q = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "open")
    if status not in {"open", "overdue", "settled", "credit", "all"}:
        status = "open"
    if status == "open":
        rows = open_rows
    elif status == "overdue":
        rows = open_rows.filter(**{due_field + "__lt": today})
    elif status == "settled":
        rows = rows.filter(order_due=0)
    elif status == "credit":
        rows = rows.filter(order_due__lt=0)
    if q:
        rows = rows.filter(Q(**{name_field + "__icontains": q}) | Q(**{reference_field + "__icontains": q}))
    page = Paginator(rows.order_by(due_field, "pk"), 25).get_page(request.GET.get("page"))
    data.update(page=page, q=q, status=status, today=today, total=totals["total"] or Decimal("0"),
                aging=[(label, totals[f"b{i}"] or Decimal("0")) for i, (label, _) in enumerate(buckets)])
    return page


@policy.access
def payables(request, scope):
    data = context(request, scope, "payables")
    store = data["branch"]
    rows = services.payable_rows(request.user, store).filter(received_sum__gt=0)
    page = register_rows(request, rows, data, "payable_term__due_on", "supplier__name", "number")
    data["can_due"] = policy.allowed(request.user, scope, "payables", "set_due")
    data["can_settle"] = policy.allowed(request.user, scope, "payables", "settle")
    if data["can_settle"]:
        data["accounts"] = funding_accounts(store)
        data["methods"] = PurchasePayment.Method.choices
    for row in page:
        row.key = uuid4()
        row.due_on = row.payable_term.due_on if hasattr(row, "payable_term") else None
    # Include original recorded payments, with funding source when linked.
    selected = request.GET.get("order", "")
    if selected.isascii() and selected.isdecimal() and len(selected) <= 18:
        order = rows.filter(pk=int(selected)).first()
        if order:
            data["detail"] = order
            data["payments"] = PurchasePayment.objects.filter(purchase_order=order, supplier=order.supplier).select_related(
                "treasury_settlement__fund_entry__source")
    return render(request, "obligations/payables.html", data)


@policy.access
def receivables(request, scope):
    data = context(request, scope, "receivables")
    store = data["branch"]
    rows = services.receivable_rows(store)
    page = register_rows(request, rows, data, "due_on", "customer__name", "reference")
    data["can_register"] = policy.allowed(request.user, scope, "receivables", "register")
    data["can_collect"] = policy.allowed(request.user, scope, "receivables", "collect")
    if data["can_register"]:
        data["customers"] = Customer.objects.filter(business_entity_id=scope.business_id, is_active=True)
    if data["can_collect"]:
        data["accounts"] = funding_accounts(store)
    for row in page:
        row.key = uuid4()
    selected = request.GET.get("receivable", "")
    if selected.isascii() and selected.isdecimal() and len(selected) <= 18:
        row = rows.filter(pk=int(selected)).first()
        if row:
            data["detail"] = row
            data["collections"] = row.collections.filter(fund_entry__store=store, fund_entry__kind=FundEntry.Kind.CUSTOMER_RECEIPT,
            fund_entry__destination__store=store).select_related("fund_entry__destination", "fund_entry__actor").order_by("-pk")
    return render(request, "obligations/receivables.html", data)


def write(request, scope, *, form_type, operation, target):
    form = form_type(request.POST)
    if set(request.POST) - set(form.fields) - {"csrfmiddlewaretoken", "workspace_revision"}:
        raise PermissionDenied
    if form.is_valid():
        try:
            operation(scope, request.user, **form.cleaned_data)
        except (services.Error, ValidationError, ValueError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Transaction recorded.")
    else:
        messages.error(request, "; ".join(str(e) for errors in form.errors.values() for e in errors))
    return redirect("obligations:" + target)


@policy.access
def set_due(request, scope):
    return write(request, scope, form_type=forms.DueForm, operation=services.set_due, target="payables")


@policy.access
def settle(request, scope):
    return write(request, scope, form_type=forms.SettlementForm, operation=services.settle, target="payables")


@policy.access
def register(request, scope):
    return write(request, scope, form_type=forms.RegisterForm, operation=services.register, target="receivables")


@policy.access
def collect(request, scope):
    return write(request, scope, form_type=forms.CollectionForm, operation=services.collect, target="receivables")
