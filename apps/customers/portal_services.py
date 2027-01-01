"""Transactional invitation and explicit owner review. Never infer a link from email."""
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.core.transaction_security import lock_business_for_operation
from apps.core.runtime_module_security import lock_runtime_modules
from apps.core import store_customers
from . import portal_policy as policy
from .models import Customer, CustomerConnectionSettings, CustomerPortalProfile, CustomerRelationship

Status = CustomerRelationship.Status


def _business(pk):
    business = lock_business_for_operation(pk)
    lock_runtime_modules(("aes.retail.customers",))
    return business


def _owner(actor, scope):
    if not scope:
        raise PermissionDenied
    business = _business(scope.business_id)
    if business.primary_owner_id != actor.pk or not policy.owner_allowed(actor, scope):
        raise PermissionDenied
    return business


@transaction.atomic
def settings_change(actor, scope, *, operation):
    business = _owner(actor, scope)
    row, _ = CustomerConnectionSettings.objects.select_for_update().get_or_create(business=business)
    if operation == "enable":
        row.accepting = True
    elif operation == "disable":
        row.accepting = False
        row.code = uuid4()
    elif operation == "rotate":
        row.code = uuid4()
    else:
        raise ValidationError("Invalid invitation operation.")
    row.save(update_fields=["accepting", "code", "updated_at"])
    audit.record(audit.Action.CONFIG, "customers", user=actor, instance=row,
                 new={"accepting": row.accepting}, message="Customer connection invitation updated")
    return row


@transaction.atomic
def apply(actor, *, code, name):
    if not policy.buyer_allowed(actor):
        raise PermissionDenied
    if not name.strip() or len(name.strip()) > 150:
        raise ValidationError("Enter your customer name.")
    business_id = CustomerConnectionSettings.objects.filter(code=code, accepting=True).values_list("business_id", flat=True).first()
    if not business_id:
        raise ValidationError("This business invitation is unavailable.")
    business = _business(business_id)
    if (not CustomerConnectionSettings.objects.select_for_update().filter(business=business, code=code, accepting=True).exists()
            or not policy.available(business) or business.primary_owner_id == actor.pk):
        raise ValidationError("This business invitation is unavailable.")
    return request_connection(actor, business, name)


def request_connection(actor, business, name):
    """Called only after validating the invitation or published storefront under the tenant lock."""
    if not name.strip() or len(name.strip()) > 150:
        raise ValidationError("Enter your customer name.")
    profile, _ = CustomerPortalProfile.objects.get_or_create(user=actor)
    row, created = CustomerRelationship.objects.get_or_create(
        profile=profile, business=business, defaults={"requested_name": name.strip()})
    if created:
        audit.record(audit.Action.CREATE, "customers", user=actor, instance=row,
                     new={"business": business.pk, "status": row.status}, message="Customer connection requested")
    return row


@transaction.atomic
def review(actor, scope, *, relationship_id, decision, customer_id=None):
    business = _owner(actor, scope)
    row = CustomerRelationship.objects.select_for_update().filter(pk=relationship_id, business=business).select_related("profile__user").first()
    if not row or row.profile.user_id == actor.pk:
        raise PermissionDenied
    old = row.status
    if decision in {"link", "create", "reject"}:
        if old != Status.PENDING:
            raise ValidationError("This request has already been reviewed.")
        if decision == "reject":
            row.status = Status.REJECTED
        else:
            if not policy.buyer_allowed(row.profile.user):
                raise ValidationError("The customer account is unavailable.")
            if decision == "create":
                if not store_customers.visible(actor, scope, store_customers.CREATE):
                    raise PermissionDenied
                # No automatic matching, discount grants or contact assertions.
                customer = Customer.objects.create(business_entity=business, name=row.requested_name)
            else:
                customer = Customer.objects.select_for_update().filter(
                    pk=customer_id, business_entity=business, is_active=True).first()
                if not customer or CustomerRelationship.objects.filter(customer=customer).exists():
                    raise ValidationError("Choose an active, unlinked customer in this business.")
            row.customer = customer
            row.status = Status.APPROVED
    elif decision == "suspend" and old == Status.APPROVED:
        row.status = Status.SUSPENDED
    elif decision == "resume" and old == Status.SUSPENDED:
        if (not policy.buyer_allowed(row.profile.user) or not Customer.objects.select_for_update().filter(
                pk=row.customer_id, business_entity=business, is_active=True).exists()):
            raise ValidationError("The linked customer or account is unavailable.")
        row.status = Status.APPROVED
    else:
        raise ValidationError("Invalid connection decision.")
    row.reviewed_by, row.reviewed_at = actor, timezone.now()
    row.save(update_fields=["customer", "status", "reviewed_by", "reviewed_at", "updated_at"])
    audit.record(audit.Action.UPDATE, "customers", user=actor, instance=row, old={"status": old},
                 new={"status": row.status, "customer": row.customer_id}, message="Customer connection reviewed")
    return row


def approved_customers(actor):
    """Future commerce operations must recheck tenant, account, customer and entitlement."""
    from django.db.models import F
    if not policy.buyer_allowed(actor):
        return CustomerRelationship.objects.none()
    rows = CustomerRelationship.objects.filter(
        profile__user=actor, status=Status.APPROVED, business__is_active=True,
        customer__is_active=True, customer__business_entity_id=F("business_id")).select_related("business")
    return rows.filter(pk__in=[row.pk for row in rows if policy.available(row.business)])
