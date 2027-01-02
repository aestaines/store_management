from uuid import uuid4

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core import store_treasury, store_expenses, store_commerce
from apps.expenses.models import ExpenseCategory
from apps.sales.models import CashCollection, CashDeposit, DepositAllocation, StatementCheck
from apps.stores.models import Store
from . import forms, services
from .models import ExpenseRequest, FundAccount, FundEntry, FundReconciliation


def get_branch(scope):
    return get_object_or_404(Store, pk=scope.branch_id, business_entity_id=scope.business_id, is_active=True)


def permissions(request, scope, resource, actions):
    return {action: store_treasury.allowed(request.user, scope, resource, action) for action in actions}


FUND_ACTIONS = ("create", "fund", "transfer", "reconcile", "import")
FUND_TABS = (
    ("overview", "Overview", "fa-chart-pie", None),
    ("accounts", "Accounts", "fa-wallet", None),
    ("funding", "Funding", "fa-arrow-down-long", "fund"),
    ("transfers", "Transfers", "fa-right-left", "transfer"),
    ("imports", "Collections & deposits", "fa-building-columns", "import"),
    ("driver_cash", "Driver cash", "fa-truck", None),
    ("reconciliation", "Reconciliation", "fa-scale-balanced", None),
    ("ledger", "Transactions", "fa-list-check", None),
)


def tab_url(tab):
    # All tabs retain the original authorized funds page and route identity.
    return reverse("treasury:index") + (f"?tab={tab}" if tab != "overview" else "")


def show_driver_cash(scope):
    from apps.commerce.driver_cash import treasury_rows
    from apps.core.entitlements import module_status
    from apps.core.action_registry import DELIVERY
    # Treasury retains read access to its own custody records after plan changes.
    # This never confers Delivery Management permissions.
    entitled = store_commerce.enabled() and module_status(
        business_id=scope.business_id, branch_id=scope.branch_id, key=DELIVERY).entitled
    return entitled or treasury_rows(scope).exists()


def workspace_tabs(rights, *, can_funds, can_expenses, driver_cash=False):
    tabs = []
    if can_funds:
        tabs.extend({"key": key, "label": label, "icon": icon, "url": tab_url(key)}
                    for key, label, icon, action in FUND_TABS if (not action or rights[action])
                    and (key != "driver_cash" or driver_cash))
    if can_expenses:
        tabs.append({"key": "expenses", "label": "Expense approvals & payments", "icon": "fa-file-invoice-dollar",
                     "url": reverse("treasury:expense_list")})
    return tabs


@store_treasury.access
def index(request, scope):
    store = get_branch(scope)
    rights = permissions(request, scope, "funds", FUND_ACTIONS)
    can_expenses = store_treasury.allowed(request.user, scope, "expenses")
    tabs = workspace_tabs(rights, can_funds=True, can_expenses=can_expenses, driver_cash=show_driver_cash(scope))
    # Preserve old ledger pagination bookmarks while making the overview the default.
    tab = request.GET.get("tab") or ("ledger" if "page" in request.GET else "overview")
    if len(request.GET.getlist("tab")) > 1 or tab not in {item["key"] for item in tabs if item["key"] != "expenses"}:
        raise PermissionDenied
    data = dict(branch=store, revision=scope.revision, rights=rights, tabs=tabs, tab=tab)
    accounts = []
    if tab in {"overview", "accounts", "funding", "transfers", "imports", "reconciliation"}:
        queryset = FundAccount.objects.filter(store=store)
        if tab not in {"overview", "accounts"}:
            queryset = queryset.filter(is_active=True)
        accounts = list(queryset)
        data["active"] = [a for a in accounts if a.is_active]
    if tab in {"overview", "accounts"}:
        for account in accounts:
            account.current_balance = account.balance
        data.update(accounts=accounts, balance=sum(a.current_balance for a in accounts),
                    kind_choices=FundAccount.Kind.choices)
    if tab in {"overview", "ledger"}:
        entries = FundEntry.objects.filter(store=store).select_related("source", "destination", "actor")
        if tab == "overview":
            data["recent_entries"] = entries[:5]
        else:
            kind = request.GET.get("kind", "")
            q = request.GET.get("q", "").strip()[:150]
            if kind not in FundEntry.Kind.values:
                kind = ""
            if kind:
                entries = entries.filter(kind=kind)
            if q:
                entries = entries.filter(Q(reference__icontains=q) | Q(note__icontains=q) |
                                         Q(source__name__icontains=q) | Q(destination__name__icontains=q))
            page = Paginator(entries, 50).get_page(request.GET.get("page"))
            data.update(entries=page, kind=kind, q=q, entry_kinds=FundEntry.Kind.choices)
    if tab == "driver_cash":
        from apps.commerce import driver_cash
        rows = Paginator(driver_cash.treasury_rows(scope), 25).get_page(request.GET.get("page"))
        for row in rows:
            row.remaining = row.amount - row.received_total
        data.update(driver_cash_rows=rows, driver_cash_summary=driver_cash.treasury_summary(scope),
                    can_open_orders=store_commerce.visible(request.user, scope))
    if tab == "overview":
        owner_summary = []
        if store.business_entity.primary_owner_id == request.user.pk:
            for sibling in Store.objects.filter(business_entity_id=scope.business_id, is_active=True):
                total = data["balance"] if sibling.pk == store.pk else sum(
                    a.balance for a in FundAccount.objects.filter(store=sibling))
                owner_summary.append((sibling.name, sibling.currency_symbol, total))
        data["owner_summary"] = owner_summary
    elif tab == "funding":
        data["fund_key"] = uuid4()
    elif tab == "transfers":
        data["transfer_key"] = uuid4()
    elif tab == "reconciliation":
        data["reconciliations"] = Paginator(FundReconciliation.objects.filter(account__store=store)
            .select_related("account", "actor").order_by("-pk"), 30).get_page(request.GET.get("page"))
    elif tab == "imports":
        from apps.sales.deposits import available
        data.update(collections=available(store.business_entity).filter(shift__store=store).select_related("recipient")[:100],
                    deposits=CashDeposit.objects.filter(store=store, business_id=scope.business_id, voided_at__isnull=True,
                        treasury_entry__isnull=True).filter(Exists(
                            StatementCheck.objects.filter(deposit_id=OuterRef("pk"), credited=OuterRef("amount"))))[:100],
                    cash_accounts=[a for a in accounts if a.kind in {FundAccount.Kind.CASH, FundAccount.Kind.PETTY}],
                    bank_accounts=[a for a in accounts if a.kind == FundAccount.Kind.BANK],
                    collection_key=uuid4(), deposit_key=uuid4())
    return render(request, "treasury/index.html", data)


def write(request, scope, form_class, execute, target="treasury:index", *, tab=None):
    form = form_class(request.POST, request.FILES)
    if (set(request.POST) - set(form.fields) - {"csrfmiddlewaretoken", "workspace_revision"}
            or set(request.FILES) - set(form.fields)):
        raise PermissionDenied
    if not form.is_valid():
        messages.error(request, "; ".join(str(error) for errors in form.errors.values() for error in errors))
    else:
        try:
            execute(form.cleaned_data)
        except (services.TreasuryError, ValueError, ValidationError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Transaction recorded.")
    return redirect(tab_url(tab) if tab else target)


@store_treasury.access
def account_create(request, scope):
    return write(request, scope, forms.AccountForm,
                 lambda d: services.create_account(scope, request.user, **d), tab="accounts")


@store_treasury.access
def account_deactivate(request, scope):
    return write(request, scope, forms.AccountId, lambda d: services.deactivate(scope, request.user, pk=d["account"]), tab="accounts")


@store_treasury.access
def fund(request, scope):
    return write(request, scope, forms.FundingForm,
                 lambda d: services.fund(scope, request.user, pk=d["account"], key=d["key"], kind=d["kind"],
                                         amount=d["amount"], ref=d["reference"], note=d["note"]), tab="funding")


@store_treasury.access
def transfer(request, scope):
    return write(request, scope, forms.TransferForm,
                 lambda d: services.transfer(scope, request.user, source_id=d["source"], destination_id=d["destination"],
                                             key=d["key"], amount=d["amount"], ref=d["reference"], note=d["note"]), tab="transfers")


@store_treasury.access
def reconcile(request, scope):
    return write(request, scope, forms.ReconcileForm,
                 lambda d: services.reconcile(scope, request.user, pk=d["account"], actual=d["actual"],
                                              ref=d["reference"], note=d["note"]), tab="reconciliation")


@store_treasury.access
def import_collection(request, scope):
    return write(request, scope, forms.ImportForm,
                 lambda d: services.import_collection(scope, request.user, collection_id=d["origin"],
                                                      account_id=d["account"], key=d["key"]), tab="imports")


@store_treasury.access
def import_deposit(request, scope):
    return write(request, scope, forms.ImportForm,
                 lambda d: services.import_deposit(scope, request.user, deposit_id=d["origin"],
                                                   account_id=d["account"], key=d["key"]), tab="imports")


@store_treasury.access
def expense_list(request, scope):
    store = get_branch(scope)
    rights = permissions(request, scope, "expenses", ("request", "approve", "pay", "pay_drawer"))
    rows = ExpenseRequest.objects.filter(store=store, category__business_entity_id=scope.business_id)
    if not (rights["approve"] or rights["pay"]):
        rows = rows.filter(requested_by=request.user)
    owner_exception = rights["approve"] and services.can_owner_self_approve(request.user, scope.business_id)
    totals = {item["status"]: item["amount"] for item in rows.order_by().values("status").annotate(amount=Sum("amount"))}
    summary = [(label, totals.get(value, 0)) for value, label in ExpenseRequest.Status.choices if value != "rejected"]
    status = request.GET.get("status", "")
    if status and status not in ExpenseRequest.Status.values:
        status = ""
    q = request.GET.get("q", "").strip()[:100]
    if status:
        rows = rows.filter(status=status)
    if q:
        rows = rows.filter(Q(payee__icontains=q) | Q(description__icontains=q) | Q(category__name__icontains=q))
    rows = Paginator(rows.select_related("category", "requested_by", "reviewed_by", "paid_by",
                                         "fund_entry__source", "drawer_event__shift__terminal"), 30).get_page(request.GET.get("page"))
    accounts = list(FundAccount.objects.filter(store=store, is_active=True)) if rights["pay"] else []
    for account in accounts:
        account.current_balance = account.balance
    for row in rows:
        row.payment_key = uuid4()
        row.self_review = row.requested_by_id == request.user.pk
        row.can_review = rights["approve"] and row.status == ExpenseRequest.Status.PENDING and (
            not row.self_review or owner_exception)
        row.payment_accounts = [a for a in accounts if a.current_balance >= row.amount] if (
            rights["pay"] and row.status == ExpenseRequest.Status.APPROVED) else []
    can_funds = store_treasury.allowed(request.user, scope, "funds")
    fund_rights = permissions(request, scope, "funds", FUND_ACTIONS) if can_funds else {}
    operational_submit = store_expenses.visible(request.user, scope, "expenses:request_submit")
    operational_history = store_expenses.visible(request.user, scope, "expenses:request_list")
    return render(request, "treasury/expenses.html", dict(branch=store, revision=scope.revision, rights=rights, rows=rows,
        operational_submit=operational_submit, operational_history=operational_history,
        request_action=reverse("treasury:expense_request"),
        tabs=workspace_tabs(fund_rights, can_funds=can_funds, can_expenses=True,
                            driver_cash=can_funds and show_driver_cash(scope)), tab="expenses",
        categories=ExpenseCategory.objects.filter(business_entity_id=scope.business_id, is_active=True),
        owner_exception=owner_exception, can_funds=can_funds, summary=summary,
        status=status, statuses=ExpenseRequest.Status.choices, q=q, request_key=uuid4()))


@store_treasury.access
def expense_request(request, scope):
    return write(request, scope, forms.ExpenseRequestForm,
                 lambda d: services.request_expense(scope, request.user, key=d["key"], category_id=d["category"],
                                                    amount=d["amount"], payee=d["payee"], description=d["description"]),
                 "treasury:expense_list")


@store_treasury.access
def expense_review(request, scope):
    return write(request, scope, forms.ReviewForm,
                 lambda d: services.review(scope, request.user, pk=d["request_id"], approve=d["decision"] == "approve",
                                           drawer_allowed=d["drawer_allowed"], note=d["note"]), "treasury:expense_list")


@store_treasury.access
def expense_pay(request, scope):
    return write(request, scope, forms.PayForm,
                 lambda d: services.pay(scope, request.user, pk=d["request_id"], account_id=d["account"], key=d["key"],
                                        ref=d["reference"], receipt=d["receipt"]), "treasury:expense_list")
