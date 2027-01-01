"""Business-wide customer exposure and credit rules; no duplicate accounts ledger."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from .models import CustomerCreditPolicy

MONEY = DecimalField(max_digits=18, decimal_places=2)
ZERO = Decimal("0.00")


class CreditError(ValueError):
    pass


def enabled():
    return settings.ERP_CUSTOMER_CREDIT_POLICY_ENABLED


def owner_allowed(actor, scope):
    from apps.accounts.business_access import business_administration_role
    from apps.core import store_customers, store_obligations
    from .portal_policy import portal_only
    return bool(enabled() and actor.is_authenticated and actor.is_active
                and not actor.is_superuser and not actor.is_staff and not portal_only(actor)
                and scope and scope.branch_id
                and business_administration_role(actor, scope.business_id) == "owner"
                and store_customers.visible(actor, scope)
                and store_obligations.allowed(actor, scope, "receivables"))


def balances(customer, currency):
    """Count every same-business receivable, including inactive branches.

    Compute the remaining amount per document before summation. Only valid
    collections from that document's branch reduce exposure. Never mix
    currencies or use overpaid documents to offset unrelated balances.
    """
    from apps.obligations.models import Receivable
    from apps.treasury.models import FundEntry

    all_rows = Receivable.objects.filter(customer=customer)
    rows = all_rows.filter(store__business_entity_id=customer.business_entity_id)
    if (all_rows.exclude(store__business_entity_id=customer.business_entity_id).exists()
            or rows.exclude(store__currency_symbol=currency).exists()):
        raise CreditError("Review the customer's receivable scope or currency before using credit.")
    zero = Value(ZERO, output_field=MONEY)
    rows = rows.order_by().annotate(paid=Coalesce(
        Sum("collections__fund_entry__amount", filter=Q(
            collections__fund_entry__store_id=F("store_id"),
            collections__fund_entry__kind=FundEntry.Kind.CUSTOMER_RECEIPT,
            collections__fund_entry__destination__store_id=F("store_id"),
        )), zero, output_field=MONEY,
    )).annotate(balance=Greatest(F("amount") - F("paid"), zero, output_field=MONEY))
    totals = rows.aggregate(outstanding=Sum("balance"), overdue=Sum("balance", filter=Q(due_on__lt=timezone.localdate())))
    return {key: value or ZERO for key, value in totals.items()}


def max_due(policy):
    return timezone.localdate() + timedelta(days=policy.payment_terms_days)


def check_sale(customer, store, amount, due_on):
    """Call inside the checkout transaction after locking the Customer row.

    External/manual receivable imports lock that same customer and the
    coordinated business lock; collections remain allowed regardless of policy.
    """
    if not enabled():
        return
    policy = CustomerCreditPolicy.objects.filter(customer=customer).first()
    if (not policy or not policy.credit_enabled or policy.credit_limit <= ZERO
            or not policy.payment_terms_days or policy.currency_symbol != store.currency_symbol):
        raise CreditError("Customer credit is not enabled for this customer and currency.")
    if due_on > max_due(policy):
        raise CreditError("The agreed due date exceeds this customer's approved payment terms.")
    totals = balances(customer, policy.currency_symbol)
    if policy.block_overdue and totals["overdue"] > ZERO:
        raise CreditError("Customer has overdue receivables. Ask the owner to review the credit account.")
    if totals["outstanding"] + amount > policy.credit_limit:
        raise CreditError("This sale exceeds the customer's available credit. Ask the owner to review the credit account.")


def search_terms(customers, store):
    """Minimal policy hints for an authorized POS credit operator, not balances."""
    policies = CustomerCreditPolicy.objects.filter(
        customer__in=customers, credit_enabled=True, credit_limit__gt=0,
        currency_symbol=store.currency_symbol, payment_terms_days__gt=0)
    return {row.customer_id: max_due(row).isoformat() for row in policies}
