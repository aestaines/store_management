"""Dashboard projections. Platform figures never read tenant operations."""
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.accounts.business_access import business_administration_role
from apps.core import store_reports, store_sales
from apps.core.models import BillingStatement, BusinessSubscription, PlanChangeRequest, RegistrationRequest
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_module_security import coordinated_runtime_transaction
from apps.core.utils import day_start, next_day_start
from apps.stores.models import BusinessEntity


def platform():
    now = timezone.now()
    today = timezone.localdate(now)
    businesses = BusinessEntity.objects.filter(is_active=True)
    live = BusinessSubscription.objects.filter(
        business__is_active=True, is_active=True, plan__is_active=True, starts_at__lte=now,
    )
    active = live.filter(Q(ends_at=None) | Q(ends_at__gt=now))
    renewals = active.filter(ends_at__lte=now + timedelta(days=30)).select_related(
        "business", "plan").order_by("ends_at", "pk")
    bills = BillingStatement.objects.aggregate(
        review=Count("pk", filter=Q(status="review")),
        overdue=Count("pk", filter=Q(status="open", due__lt=today)),
        outstanding=Sum("amount", filter=Q(status__in=("open", "review"))),
    )
    return {
        "platform_cards": [
            ("Active businesses", businesses.count(), "stores:settings"),
            ("Current subscriptions", active.count(), "core:subscriptions"),
            ("New registrations", RegistrationRequest.objects.filter(status="new").count(), "core:requests"),
            ("Payments to review", bills["review"], "core:subscription_billing"),
        ],
        "platform_work": [
            ("Overdue statements", bills["overdue"], "core:subscription_billing", "?status=open"),
            ("Expired subscriptions", live.filter(ends_at__lte=now).count(), "core:subscriptions", "?status=Expired"),
            ("Businesses without a plan", businesses.filter(businesssubscription__isnull=True).count(),
             "core:subscriptions", "?status=Unenrolled"),
            ("Pending plan changes", PlanChangeRequest.objects.filter(status="pending").count(), "core:plan_changes", ""),
        ],
        "outstanding": bills["outstanding"] or 0,
        "renewal_count": renewals.count(), "renewals": renewals[:5],
    }


def branch_overview(request, scope, branch):
    from apps.reports.owner import METRICS, period_results
    from apps.reports.scope import branch_sales

    if not scope or (scope.business_id, scope.branch_id) != (branch.business_entity_id, branch.pk):
        raise PermissionDenied
    user = request.user
    today = timezone.localdate()
    role = business_administration_role(user, scope.business_id)
    result = {"dashboard_role": {"owner": "Business owner", "administrator": "Business administrator"}.get(
        role, "Personnel"), "dashboard_date": today, "branch_currency": branch.currency_symbol}
    if role == "owner" and store_reports.owner_dashboard_visible(user, scope):
        modules = (store_reports.REPORTS, store_reports.EXPENSES, store_reports.SALES, store_reports.INVENTORY)
        with coordinated_runtime_transaction(scope.business_id, modules):
            if store_reports.owner_dashboard_visible(user, scope):
                if require_operational_workspace(request, revision=scope.revision) != scope:
                    raise PermissionDenied
                totals, missing = period_results(scope.business_id, [branch.pk], today, today)
                result.update(owner_dashboard=True, owner_metrics=list(zip(METRICS, totals[branch.pk])),
                              incomplete=missing)
    if store_sales.transactions_visible(user, scope):
        with coordinated_runtime_transaction(scope.business_id, (store_reports.SALES,)):
            if store_sales.transactions_visible(user, scope):
                if require_operational_workspace(request, revision=scope.revision) != scope:
                    raise PermissionDenied
                own = branch_sales(branch).filter(
                    Q(terminal__isnull=True) | Q(terminal__store=branch), cashier=user,
                    created_at__gte=day_start(today), created_at__lt=next_day_start(today))
                result["my_receipts"] = own.count()
                result["recent_receipts"] = list(own.order_by("-created_at", "-pk").values(
                    "number", "created_at", "status")[:4])
    from apps.core import store_inventory
    from apps.core.inventory_overview_pilot import overview_visible
    if store_inventory.enabled() and overview_visible(user, scope):
        with coordinated_runtime_transaction(scope.business_id, (store_reports.INVENTORY,)):
            if overview_visible(user, scope):
                if require_operational_workspace(request, revision=scope.revision) != scope:
                    raise PermissionDenied
                result.update(stock_signals(user, scope, today))
    return result


def stock_signals(user, scope, today):
    from collections import Counter
    from apps.accounts.tenant_access import tenant_warehouses
    from apps.catalog.business_scope import business_variants
    from apps.catalog.models import ProductVariant
    from apps.core import store_inventory
    from apps.inventory.models import StockLevel
    from apps.inventory.monitor import stock_rows
    from apps.inventory.selectors import matching_stock

    locations = tenant_warehouses(user, store=scope.branch_id, workspace_business=scope.business_id).filter(
        store__business_entity_id=scope.business_id)
    if not locations.exists():
        return {"missing_location": True}
    variants = business_variants(ProductVariant.objects.filter(
        product__business_entity_id=scope.business_id, product__made_to_order=False,
        is_active=True, product__is_active=True), scope.business_id)
    levels = StockLevel.objects.filter(matching_stock(), warehouse__in=locations, variant__in=variants)
    states = Counter(row["state"] for row in stock_rows(variants, locations, levels, False, today))
    signals = [("out", "Out of stock", states["out"], "danger"), ("low", "Low stock", states["low"], "warning")]
    if store_inventory.visible(user, scope, "inventory:expiry"):
        lots = levels.filter(quantity__gt=0, batch__expiry_date__lte=today + timedelta(days=30))
        signals.extend([
            ("expired", "Expired lots", lots.filter(batch__expiry_date__lt=today).count(), "danger"),
            ("soon", "Lots expiring within 30 days", lots.filter(batch__expiry_date__gte=today).count(), "warning"),
        ])
    return {"stock_signals": signals}
