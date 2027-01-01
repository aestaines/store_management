"""Primary-owner credit policy review in the selected business workspace."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.audit_logs import services as audit
from apps.core import store_customers
from apps.core.action_registry import OBLIGATIONS
from apps.core.forms import BootstrapFormMixin
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from apps.stores.models import Store
from . import credit
from .models import Customer, CustomerCreditPolicy

FIELDS = ("classification", "credit_enabled", "credit_limit", "payment_terms_days", "block_overdue")


class PolicyForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = CustomerCreditPolicy
        fields = FIELDS
        labels = {"classification": "Customer classification", "credit_enabled": "Allow new credit sales",
                  "credit_limit": "Approved credit limit", "payment_terms_days": "Maximum payment term (days)",
                  "block_overdue": "Block new credit when overdue"}


def version(scope, customer, policy):
    return signing.Signer(salt="customer-credit-policy").sign_object(
        [scope.revision, customer.pk, policy.updated_at.isoformat() if policy.pk else None])


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def policy_detail(request, pk):
    scope = current_workspace(request.user, request.session)
    if not credit.owner_allowed(request.user, scope):
        raise PermissionDenied
    post = request.method == "POST"
    if post and (request.GET or request.FILES or request.POST.getlist("workspace_revision") != [scope.revision]
                 or any(len(value) != 1 for _, value in request.POST.lists())
                 or set(request.POST) - {*FIELDS, "workspace_revision", "version", "csrfmiddlewaretoken"}):
        raise PermissionDenied
    with authorized_runtime_transaction(actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
            page_key=store_customers.PAGE.key, contracts=(store_customers.VIEW, store_customers.UPDATE),
            additional_modules=(OBLIGATIONS,)) as business:
        if (business.primary_owner_id != request.user.pk or not credit.owner_allowed(request.user, scope)
                or require_operational_workspace(request, revision=scope.revision) != scope):
            raise PermissionDenied
        store = get_object_or_404(Store, pk=scope.branch_id, business_entity_id=scope.business_id, is_active=True)
        customer = get_object_or_404(Customer.objects.select_for_update(), pk=pk, business_entity_id=scope.business_id)
        policy = CustomerCreditPolicy.objects.select_for_update().filter(customer=customer).first()
        policy = policy or CustomerCreditPolicy(customer=customer, currency_symbol=store.currency_symbol, updated_by=request.user)
        token = version(scope, customer, policy)
        try:
            if policy.currency_symbol != store.currency_symbol:
                raise credit.CreditError("Select a branch with the policy's original currency to review this account.")
            totals = credit.balances(customer, policy.currency_symbol)
            error = ""
        except credit.CreditError as exc:
            totals, error = None, str(exc)
        old = {field: str(getattr(policy, field)) for field in FIELDS}
        previous_enabled = policy.credit_enabled
        available = max(credit.ZERO, policy.credit_limit - totals["outstanding"]) if totals else None
        if not previous_enabled or not customer.is_active or (totals and policy.block_overdue and totals["overdue"] > 0):
            available = credit.ZERO if totals else None
        if not previous_enabled:
            status, status_color = "Credit not enabled", "secondary"
        elif not customer.is_active or error:
            status, status_color = "Credit blocked", "danger"
        elif policy.block_overdue and totals["overdue"] > 0:
            status, status_color = "Credit blocked · overdue", "danger"
        elif available <= credit.ZERO:
            status, status_color = "Credit limit reached", "warning"
        else:
            status, status_color = "Credit enabled", "success"
        form = PolicyForm(request.POST if post else None, instance=policy)
        if post:
            if request.POST.get("version") != token:
                raise PermissionDenied("Reopen this credit policy before saving.")
            if form.is_valid():
                if form.cleaned_data["credit_enabled"] and (error or not customer.is_active):
                    form.add_error("credit_enabled", error or "Inactive customers cannot receive new credit.")
                else:
                    saved = form.save(commit=False)
                    saved.updated_by = request.user
                    saved.save()
                    audit.record(audit.Action.UPDATE, "customers", request=request, instance=saved, old=old,
                                 new={field: str(getattr(saved, field)) for field in FIELDS},
                                 message="Owner reviewed customer credit policy")
                    messages.success(request, "Customer credit policy saved. Existing receivables are unchanged.")
                    return redirect("customer_credit:policy", pk=pk)
        return render(request, "customers/credit_policy.html", {
            "customer": customer, "form": form, "currency": policy.currency_symbol, "totals": totals,
            "available": available, "status": status, "status_color": status_color,
            "error": error, "version": token, "revision": scope.revision,
        })
