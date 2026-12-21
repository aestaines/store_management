import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from apps.core.effective_permissions import resolve_owner_action
from django.db.models import F, Q, Sum
from django.shortcuts import render
from django.utils import timezone

from apps.accounts.tenant_access import tenant_stores
from apps.catalog.models import Category, Product
from apps.core.entitlements import module_status
from apps.core.models import BillingStatement, BusinessSubscription, RegistrationRequest
from apps.core.scope import scoped_store_id
from apps.core.utils import day_start, next_day_start
from apps.customers.models import Customer
from apps.expenses.models import Expense
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.selectors import expiring_levels, inventory_valuation, matching_stock, stock_status_counts
from apps.promotions.models import Promotion
from apps.reports.scope import branch_sales
from apps.sales.models import SaleItem
from apps.sales.views import sees_all_sales, visible_sales
from apps.stores.models import BusinessEntity, Store, Warehouse
from apps.stores.workspace import current
from apps.suppliers.models import Supplier

User = get_user_model()
ZERO = Decimal("0")


def _total(qs):
    return qs.aggregate(t=Sum("total"))["t"] or ZERO


@login_required
def index(request):
    user = request.user
    today = timezone.localdate()
    if hasattr(request, "operational_access"):
        if "view_dashboard" not in request.operational_access:
            raise PermissionDenied
        own = branch_sales(user.store).filter(cashier=user,
                                  created_at__gte=day_start(today), created_at__lt=next_day_start(today))
        return render(request, "dashboard/cashier.html", {
            "branch": user.store, "can_pos": "use_pos" in request.operational_access,
            "count": own.count(), "recent": own.order_by("-created_at", "-pk")[:8],
        })
    branch = current(request)
    from apps.accounts.business_access import business_administration_role
    owner = bool(branch and business_administration_role(user, branch.business_entity_id) == "owner")
    if owner:
        if not resolve_owner_action(actor=user, business_id=branch.business_entity_id,
                                    module_key="aes.platform.dashboard", action_code="view",
                                    branch_id=branch.pk).granted:
            raise PermissionDenied
    elif not user.has_perm("accounts.view_dashboard"):
        raise PermissionDenied
    if user.is_superuser:
        now = timezone.now()
        active = BusinessSubscription.objects.filter(
            business__is_active=True, is_active=True, plan__is_active=True, starts_at__lte=now,
        ).filter(Q(ends_at=None) | Q(ends_at__gt=now))
        return render(request, "dashboard/index.html", {"platform_cards": [
            ("Active businesses", BusinessEntity.objects.filter(is_active=True).count(), "stores:settings"),
            ("Current subscriptions", active.count(), "core:subscriptions"),
            ("New registrations", RegistrationRequest.objects.filter(status="new").count(), "core:requests"),
            ("Payments to review", BillingStatement.objects.filter(status="review").count(), "core:subscription_billing"),
        ]})

    legacy = not BusinessEntity.objects.exists()
    branch = current(request)
    operational = bool(branch and (owner or tenant_stores(user).filter(pk=branch.pk).exists()))
    store_id = scoped_store_id(user) if legacy else getattr(branch, "pk", None)

    def enabled(module, permission):
        if owner:
            action = {"pos": "open", "sales": "view", "inventory": "view", "expenses": "manage"}[module]
            return resolve_owner_action(actor=user, business_id=branch.business_entity_id,
                                        module_key="aes.retail." + module, action_code=action,
                                        branch_id=branch.pk).granted
        return user.has_perm("accounts." + permission) and (legacy or (
            operational and module_status(business_id=branch.business_entity_id, branch_id=branch.pk,
                                          operator_id=user.pk, key="aes.retail." + module).ready
        ))

    ctx = {"legacy": legacy, "operational": operational, "can_pos": enabled("pos", "use_pos"),
           "can_sales": enabled("sales", "view_sales"), "can_inventory": enabled("inventory", "view_inventory")}
    if operational:
        ctx["CURRENCY"] = branch.currency_symbol
        if enabled("expenses", "manage_expenses"):
            expenses = Expense.objects.filter(store=branch, expense_date__range=(today.replace(day=1), today))
            ctx["expenses_month"] = expenses.aggregate(total=Sum("amount"))["total"] or ZERO
            ctx["expense_categories"] = (expenses.values("category__name")
                                         .annotate(total=Sum("amount")).order_by("-total", "category__name")[:5])
    if ctx["can_sales"]:
        if legacy:
            sales = visible_sales(user)
        else:
            sales = branch_sales(branch).select_related("cashier", "customer", "store")
            if not owner and not sees_all_sales(user):
                sales = sales.filter(cashier=user)
        today_qs = sales.filter(created_at__gte=day_start(today), created_at__lt=next_day_start(today))
        month_qs = sales.filter(created_at__gte=day_start(today.replace(day=1)), created_at__lt=next_day_start(today))
        ctx.update(sales_today=_total(today_qs), transactions_today=today_qs.count(), sales_month=_total(month_qs),
                   recent_sales=sales[:8])

        ctx["average_ticket"] = ctx["sales_today"] / (ctx["transactions_today"] or 1)
        days = [today - dt.timedelta(days=i) for i in range(13, -1, -1)]
        per_day = defaultdict(lambda: ZERO)
        for created, total in sales.filter(created_at__gte=day_start(days[0]), created_at__lt=next_day_start(today)).values_list("created_at", "total"):
            per_day[timezone.localtime(created).date()] += total
        ctx["sales_chart"] = {"labels": [d.strftime("%b %d") for d in days], "values": [float(per_day[d]) for d in days]}

        since = day_start(today - dt.timedelta(days=29))
        items = SaleItem.objects.filter(sale__in=sales.filter(created_at__gte=since))
        ctx["best_sellers"] = list(items.values("product_name", "unit").annotate(qty=Sum("quantity"), net=Sum("net_amount")).order_by("-qty")[:6])
        by_cat = items.values("variant__product__category__name").annotate(net=Sum("net_amount")).order_by("-net")[:8]
        ctx["category_chart"] = {"labels": [r["variant__product__category__name"] for r in by_cat], "values": [float(r["net"]) for r in by_cat]}

    if legacy:
        ctx["total_products"] = Product.objects.filter(is_active=True).count()
        ctx["total_categories"] = Category.objects.filter(is_active=True).count()
        if user.has_perm("accounts.manage_customers"):
            ctx["total_customers"] = Customer.objects.filter(is_active=True).count()
        if user.has_perm("accounts.manage_suppliers"):
            ctx["total_suppliers"] = Supplier.objects.filter(is_active=True).count()

    if ctx["can_inventory"]:
        if legacy:
            ctx["stock_status"] = stock_status_counts()
        else:
            levels = (StockLevel.objects.filter(matching_stock(), warehouse__store=branch, variant__product__is_active=True)
                      .order_by().values("variant__product_id", "variant__product__reorder_level")
                      .annotate(total=Sum("quantity")))
            ctx["stock_status"] = {
                "low": levels.filter(total__gt=0, total__lte=F("variant__product__reorder_level")).count(),
                "out": levels.filter(total__lte=0).count(),
            }
        ctx["expiring_count"] = expiring_levels(30, store_id).count()
        movements = StockMovement.objects.filter(matching_stock()).select_related("variant", "variant__product", "variant__product__base_unit", "warehouse")
        ctx["recent_movements"] = (movements.filter(warehouse__store_id=store_id) if store_id else movements)[:8]
        if not owner and user.has_perm("accounts.view_cost_price"):
            ctx["valuation"] = inventory_valuation(store_id=store_id)

    if legacy and user.has_perm("accounts.manage_users"):
        ctx["system"] = {"active_users": User.objects.filter(is_active=True).count(),
                         "stores": Store.objects.filter(is_active=True).count(),
                         "warehouses": Warehouse.objects.filter(is_active=True).count()}

    if legacy and user.has_perm("accounts.view_products"):
        promotions = Promotion.objects.all()

        if store_id:
            promotions = promotions.filter(
                Q(stores__isnull=True) | Q(stores__pk=store_id)
            ).distinct()

        ctx["total_promotions"] = promotions.count()

        ctx["active_promotions"] = promotions.filter(
            is_active=True,
            starts_on__lte=today,
            ends_on__gte=today,
        ).count()

    return render(request, "dashboard/index.html", ctx)
