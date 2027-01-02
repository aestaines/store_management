"""Owner-only physical deposit register and manual bank statement comparison."""
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, Exists, F, OuterRef, Prefetch, Subquery, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.audit_logs import services as audit
from apps.core import store_pos
from apps.stores.models import BusinessEntity, Store
from . import collections
from .models import CashDeposit, CollectionReview, DepositAllocation, StatementCheck


def available(business):
    approved = CollectionReview.objects.filter(collection_id=OuterRef("pk"), approved=True)
    allocated = DepositAllocation.objects.filter(collection_id=OuterRef("pk"), active=True)
    return collections.business_rows(business).filter(
        ~Exists(allocated), acknowledged_at__isnull=False, received__isnull=False, treasury_entry__isnull=True
    ).annotate(depositable=Case(
        When(received=F("expected"), then=F("received")),
        default=Subquery(approved.order_by("-pk").values("recount")[:1]),
    )).filter(depositable__gt=0)


def register(business):
    return CashDeposit.objects.filter(business=business, store__business_entity=business)


class DepositForm(forms.Form):
    account = forms.CharField(max_length=80)
    bank_account = forms.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    reference = forms.CharField(max_length=80)
    deposited_on = forms.DateField()
    amount = forms.DecimalField(min_value=Decimal("0.01"), max_digits=16, decimal_places=2)

    def clean(self):
        values = super().clean()
        ids = self.data.getlist("collection")
        if not 1 <= len(ids) <= 50 or not all(v.isascii() and v.isdigit() and len(v) <= 18 for v in ids):
            raise forms.ValidationError("Select between 1 and 50 collections.")
        values["collection"] = [int(v) for v in ids]
        return values


class DecisionForm(forms.Form):
    deposit = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    latest = forms.IntegerField(min_value=0, max_value=2**63 - 1)
    note = forms.CharField(max_length=500, required=False)


class CorrectionForm(forms.Form):
    deposit = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    bank_account = forms.IntegerField(min_value=1, max_value=2**63 - 1)
    note = forms.CharField(max_length=500)
    evidence = forms.CharField(max_length=255)


class CheckForm(DecisionForm):
    reference = forms.CharField(max_length=80)
    posted_on = forms.DateField()
    credited = forms.DecimalField(min_value=0, max_digits=16, decimal_places=2)


def conflict(message):
    return HttpResponse(message, status=409)


def create(request, business, data):
    ids = data["collection"]
    rows = list(available(business).filter(pk__in=ids).order_by("pk").select_for_update().select_related("shift"))
    if len(rows) != len(ids) or len({row.shift.store_id for row in rows}) != 1:
        return conflict("Choose available collections from a single branch, each only once.")
    total = sum(row.depositable for row in rows)
    if data["amount"] != total:
        return HttpResponse("The deposit slip amount must match the selected cash.", status=400)
    if not max(timezone.localdate(row.acknowledged_at) for row in rows) <= data["deposited_on"] <= timezone.localdate():
        return HttpResponse("Check the deposit date against the collection dates and today.", status=400)
    from apps.treasury.models import FundAccount

    account, reference = data["account"], data["reference"]
    banks = FundAccount.objects.select_for_update().filter(
        store_id=rows[0].shift.store_id, store__business_entity=business,
        is_active=True, kind=FundAccount.Kind.BANK,
    )
    selected_id = data.get("bank_account")
    matches = [bank for bank in banks if (bank.pk == selected_id if selected_id else bank.name.casefold() == account.casefold())]
    if selected_id and not matches:
        return HttpResponse("Choose an active registered bank account for the selected branch.", status=400)
    if len(matches) > 1:
        return conflict("More than one registered bank account matches this label.")
    bank = matches[0] if matches else None
    if bank is None and banks:
        return HttpResponse("Select an active registered bank account for the selected branch.", status=400)
    if bank is not None:
        account = bank.name
        if len(account) > 80:
            return HttpResponse("The registered bank account label exceeds the deposit label limit.", status=400)
    if CashDeposit.objects.filter(business=business, account__iexact=account, reference__iexact=reference).exists():
        return conflict("This deposit reference has already been recorded for this account.")
    deposit = CashDeposit.objects.create(
        business=business, store_id=rows[0].shift.store_id, recorded_by=request.user,
        amount=total, account=account, bank_account=bank, reference=reference, deposited_on=data["deposited_on"])
    DepositAllocation.objects.bulk_create([
        DepositAllocation(deposit=deposit, collection=row, amount=row.depositable) for row in rows])
    audit.record(audit.Action.OTHER, "pos_deposits", request=request, instance=deposit,
                 message="Deposit slip recorded", new={"amount": str(total), "collections": ids, "bank_account_id": bank.pk if bank else None})
    return success(request, "pending", "Deposit recorded. Verify it against your bank statement.")


def success(request, status, message):
    messages.success(request, message)
    return redirect(reverse("sales:cash_deposits") + "?status=" + status)


def correct_bank_account(request, business, data):
    """Link a reconciled, unimported legacy deposit without rewriting its history."""
    from apps.treasury.models import FundAccount, FundEntry

    if business.primary_owner_id != request.user.pk or request.user.is_superuser or request.user.is_staff:
        raise PermissionDenied
    deposit = get_object_or_404(register(business).select_for_update(), pk=data["deposit"])
    if deposit.voided_at or deposit.bank_account_id:
        return conflict("Only unlinked, non-voided legacy deposits can be corrected.")
    if not deposit.checks.filter(credited=deposit.amount).exists():
        return conflict("Only reconciled deposits can be corrected here.")
    if FundEntry.objects.filter(deposit=deposit).exists():
        return conflict("An imported deposit cannot be corrected through this workflow.")
    bank = FundAccount.objects.select_for_update().filter(
        pk=data["bank_account"], store_id=deposit.store_id,
        store__business_entity=business, is_active=True, kind=FundAccount.Kind.BANK,
    ).first()
    if not bank:
        return HttpResponse("Choose an active bank account belonging to this branch.", status=400)
    reason = data["note"].strip()
    evidence = data["evidence"].strip()
    if not reason or not evidence:
        return HttpResponse("A correction reason and bank evidence reference are required.", status=400)
    if register(business).filter(store_id=deposit.store_id, bank_account=bank,
                                 reference__iexact=deposit.reference).exclude(pk=deposit.pk).exists():
        return conflict("This deposit reference is already linked to the selected bank account.")
    deposit.bank_account = bank
    deposit.save(update_fields=["bank_account"])
    audit.record(audit.Action.OTHER, "pos_deposits", request=request, instance=deposit,
                 message="Legacy deposit destination linked",
                 new={"original_account": deposit.account, "bank_account_id": bank.pk,
                      "bank_account_name": bank.name, "reason": reason, "evidence": evidence})
    return success(request, "matched", "Deposit destination corrected. The original label and reconciliation are preserved.")


def compare(request, business, data, action):
    deposit = get_object_or_404(register(business).select_for_update(), pk=data["deposit"])
    last = deposit.checks.order_by("-pk").first()
    if deposit.voided_at or (last and not last.difference) or data["latest"] != (last.pk if last else 0):
        return conflict("This deposit changed or is already closed. Refresh the register.")
    if action == "void":
        if last or not data["note"]:
            return HttpResponse("Only unchecked slips can be voided. A reason is required.", status=400)
        deposit.voided_at, deposit.voided_by, deposit.void_reason = timezone.now(), request.user, data["note"]
        deposit.save(update_fields=["voided_at", "voided_by", "void_reason"])
        deposit.allocations.update(active=None)
        audit.record(audit.Action.OTHER, "pos_deposits", request=request, instance=deposit,
                     message="Deposit entry voided", new={"reason": data["note"]})
        return success(request, "void", "Entry voided. Its collections are available again.")
    if not deposit.deposited_on <= data["posted_on"] <= timezone.localdate():
        return HttpResponse("The posting date must be between the deposit date and today.", status=400)
    if (last or data["credited"] != deposit.amount) and not data["note"]:
        return HttpResponse("Provide a note for a difference or follow-up check.", status=400)
    used = StatementCheck.objects.filter(deposit__business=business, deposit__account__iexact=deposit.account,
                                         reference__iexact=data["reference"]).exclude(deposit=deposit)
    if used.exists():
        return conflict("This statement reference is already linked to another deposit for this account.")
    check = deposit.checks.create(checked_by=request.user, posted_on=data["posted_on"],
                                  reference=data["reference"], credited=data["credited"], note=data["note"])
    audit.record(audit.Action.OTHER, "pos_deposits", request=request, instance=check,
                 message="Statement checked", new={"deposit": deposit.pk, "credited": str(check.credited),
                                                   "difference": str(check.difference)})
    if check.difference:
        return success(request, "difference", "Bank difference recorded. The deposit remains open.")
    return success(request, "matched", "Bank credit matched. Deposit reconciled.")


def write(request, scope):
    action = request.POST.get("action")
    kind = {"deposit": DepositForm, "check": CheckForm, "void": DecisionForm, "correct_bank": CorrectionForm}.get(action)
    if not kind or request.GET or request.FILES:
        raise PermissionDenied
    form = kind(request.POST)
    allowed = set(form.fields) | ({"collection"} if action == "deposit" else set())
    if (request.POST.get("revision") != scope.revision or request.POST.get("confirm") != "yes"
            or set(request.POST) - allowed - {"csrfmiddlewaretoken", "revision", "action", "confirm"}
            or any(len(v) != 1 and k != "collection" for k, v in request.POST.lists())):
        raise PermissionDenied
    if not form.is_valid():
        return HttpResponse("Check the selected cash, dates, reference and amount.", status=400)
    with collections.coordinated_runtime_transaction(scope.business_id, (store_pos.POS,)) as business:
        if (collections.current_workspace(request.user, request.session) != scope
                or not collections.can_monitor(request.user, business)):
            raise PermissionDenied
        if action == "deposit":
            return create(request, business, form.cleaned_data)
        if action == "correct_bank":
            return correct_bank_account(request, business, form.cleaned_data)
        return compare(request, business, form.cleaned_data, action)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def index(request):
    scope = collections.current_workspace(request.user, request.session)
    if not scope or not store_pos.ready():
        raise PermissionDenied
    if request.method == "POST":
        return write(request, scope)
    business = get_object_or_404(BusinessEntity, pk=scope.business_id, is_active=True)
    if not collections.can_monitor(request.user, business):
        raise PermissionDenied
    rows = register(business)
    checks = StatementCheck.objects.filter(deposit_id=OuterRef("pk"))
    checked = Exists(checks)
    matched = Exists(checks.filter(credited=OuterRef("amount")))
    live = rows.filter(voided_at__isnull=True)
    groups = {"available": available(business), "pending": live.filter(~checked),
              "difference": live.filter(checked, ~matched), "matched": live.filter(matched),
              "void": rows.filter(voided_at__isnull=False)}
    tab = request.GET.get("status", "available")
    if (tab not in groups or set(request.GET) - {"status", "branch", "page"}
            or any(len(values) != 1 for _, values in request.GET.lists())):
        raise PermissionDenied
    branches = list(Store.objects.filter(business_entity=business).order_by("name", "pk"))
    branch = request.GET.get("branch", "")
    if branch:
        if branch not in {str(store.pk) for store in branches}:
            raise PermissionDenied
        groups = {key: qs.filter(**{"shift__store_id" if key == "available" else "store_id": branch})
                  for key, qs in groups.items()}
    listing = groups[tab]
    if tab == "available":
        listing = listing.select_related("shift__terminal", "shift__store", "recipient")
    else:
        listing = listing.select_related("store", "recorded_by", "voided_by", "bank_account").prefetch_related(
            "allocations", Prefetch("checks", queryset=StatementCheck.objects.select_related("checked_by").order_by("-pk"),
                                    to_attr="history"))
    page = Paginator(listing.order_by("-pk"), 50 if tab == "available" else 15).get_page(request.GET.get("page"))
    # Suggestions are branch-scoped; standalone POS still supports manual labels.
    bank_accounts = []
    if tab in {"available", "matched"}:
        from apps.treasury.models import FundAccount
        bank_accounts = list(FundAccount.objects.filter(
            store__business_entity=business, store__is_active=True,
            is_active=True, kind=FundAccount.Kind.BANK,
        ).order_by("store_id", "name", "pk").values("pk", "store_id", "name"))
    can_correct = (business.primary_owner_id == request.user.pk
                   and not request.user.is_staff and not request.user.is_superuser)
    if tab == "matched" and can_correct:
        from apps.treasury.models import FundEntry
        imported = set(FundEntry.objects.filter(deposit_id__in=[row.pk for row in page]).values_list("deposit_id", flat=True))
        for row in page:
            row.correction_accounts = [bank for bank in bank_accounts if bank["store_id"] == row.store_id] if not row.bank_account_id and row.pk not in imported else []
    return render(request, "sales/deposits.html", {
        "title": "Cash deposits", "business": business, "revision": scope.revision, "page": page,
        "counts": {key: qs.count() for key, qs in groups.items()}, "tab": tab, "branch": branch,
        "branches": branches, "today": timezone.localdate(), "bank_accounts": bank_accounts,
    })
