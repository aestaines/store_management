from uuid import uuid4

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect, render

from apps.core import store_treasury
from apps.expenses.models import ExpenseCategory
from apps.sales.models import CashCollection, CashDeposit, DepositAllocation, StatementCheck
from apps.stores.models import Store
from . import forms, services
from .models import ExpenseRequest, FundAccount, FundEntry, FundReconciliation


def get_branch(scope):
    return get_object_or_404(Store, pk=scope.branch_id, business_entity_id=scope.business_id, is_active=True)


def permissions(request, scope, resource, actions):
    return {action: store_treasury.allowed(request.user, scope, resource, action) for action in actions}


@store_treasury.access
def index(request, scope):
    store = get_branch(scope)
    rights = permissions(request, scope, "funds", ("create", "fund", "transfer", "reconcile", "import"))
    accounts = list(FundAccount.objects.filter(store=store))
    for account in accounts:
        account.current_balance = account.balance
    owner_summary = []
    if store.business_entity.primary_owner_id == request.user.pk:
        for sibling in Store.objects.filter(business_entity_id=scope.business_id, is_active=True):
            rows = FundAccount.objects.filter(store=sibling)
            owner_summary.append((sibling.name, sibling.currency_symbol, sum(a.balance for a in rows)))
    collections = deposits = []
    if rights["import"]:
        from apps.sales.deposits import available
        collections = available(store.business_entity).filter(shift__store=store).select_related("recipient")[:100]
        deposits = CashDeposit.objects.filter(store=store, business_id=scope.business_id, voided_at__isnull=True,
                                             treasury_entry__isnull=True).filter(Exists(
            StatementCheck.objects.filter(deposit_id=OuterRef("pk"), credited=OuterRef("amount"))))[:100]
    return render(request, "treasury/index.html", dict(
        branch=store, revision=scope.revision, rights=rights, accounts=accounts,
        active=[a for a in accounts if a.is_active], balance=sum(a.current_balance for a in accounts),
        entries=Paginator(FundEntry.objects.filter(store=store).select_related("source", "destination", "actor"), 50)
            .get_page(request.GET.get("page")),
        reconciliations=FundReconciliation.objects.filter(account__store=store).select_related("account", "actor")
            .order_by("-pk")[:20],
        kind_choices=FundAccount.Kind.choices, owner_summary=owner_summary, collections=collections, deposits=deposits,
        fund_key=uuid4(), transfer_key=uuid4(), collection_key=uuid4(), deposit_key=uuid4(),
        can_expenses=store_treasury.allowed(request.user, scope, "expenses")))


def write(request, scope, form_class, execute, target="treasury:index"):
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
    return redirect(target)


@store_treasury.access
def account_create(request, scope):
    return write(request, scope, forms.AccountForm,
                 lambda d: services.create_account(scope, request.user, **d))


@store_treasury.access
def account_deactivate(request, scope):
    return write(request, scope, forms.AccountId, lambda d: services.deactivate(scope, request.user, pk=d["account"]))


@store_treasury.access
def fund(request, scope):
    return write(request, scope, forms.FundingForm,
                 lambda d: services.fund(scope, request.user, pk=d["account"], key=d["key"], kind=d["kind"],
                                         amount=d["amount"], ref=d["reference"], note=d["note"]))


@store_treasury.access
def transfer(request, scope):
    return write(request, scope, forms.TransferForm,
                 lambda d: services.transfer(scope, request.user, source_id=d["source"], destination_id=d["destination"],
                                             key=d["key"], amount=d["amount"], ref=d["reference"], note=d["note"]))


@store_treasury.access
def reconcile(request, scope):
    return write(request, scope, forms.ReconcileForm,
                 lambda d: services.reconcile(scope, request.user, pk=d["account"], actual=d["actual"],
                                              ref=d["reference"], note=d["note"]))


@store_treasury.access
def import_collection(request, scope):
    return write(request, scope, forms.ImportForm,
                 lambda d: services.import_collection(scope, request.user, collection_id=d["origin"],
                                                      account_id=d["account"], key=d["key"]))


@store_treasury.access
def import_deposit(request, scope):
    return write(request, scope, forms.ImportForm,
                 lambda d: services.import_deposit(scope, request.user, deposit_id=d["origin"],
                                                   account_id=d["account"], key=d["key"]))


@store_treasury.access
def expense_list(request, scope):
    store = get_branch(scope)
    rights = permissions(request, scope, "expenses", ("request", "approve", "pay", "pay_drawer"))
    rows = ExpenseRequest.objects.filter(store=store, category__business_entity_id=scope.business_id)
    if not (rights["approve"] or rights["pay"]):
        rows = rows.filter(requested_by=request.user)
    rows = Paginator(rows.select_related("category", "requested_by", "reviewed_by", "paid_by",
                                         "fund_entry__source", "drawer_event__shift__terminal"), 30).get_page(request.GET.get("page"))
    for row in rows:
        row.payment_key = uuid4()
    return render(request, "treasury/expenses.html", dict(branch=store, revision=scope.revision, rights=rights, rows=rows,
        categories=ExpenseCategory.objects.filter(business_entity_id=scope.business_id, is_active=True),
        accounts=FundAccount.objects.filter(store=store, is_active=True) if rights["pay"] else [],
        request_key=uuid4(), can_funds=store_treasury.allowed(request.user, scope, "funds")))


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
