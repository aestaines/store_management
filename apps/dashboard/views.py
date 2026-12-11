import datetime as dt
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum, Q

from apps.promotions.models import Promotion
from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from apps.catalog.models import Category, Product
from apps.core.decorators import access_required
from apps.core.scope import scoped_store_id
from apps.core.utils import day_start, next_day_start
from apps.customers.models import Customer
from apps.inventory.models import StockMovement
from apps.inventory.selectors import expiring_levels, inventory_valuation, stock_status_counts
from apps.sales.models import SaleItem
from apps.sales.views import visible_sales
from apps.stores.models import Store, Warehouse
from apps.suppliers.models import Supplier

User = get_user_model()
ZERO = Decimal("0")


def _total(qs):
    return qs.aggregate(t=Sum("total"))["t"] or ZERO


@access_required("accounts.view_dashboard")
def index(request):
    user = request.user
    today = timezone.localdate()
    store_id = scoped_store_id(user)
    ctx = {"can_sales": user.has_perm("accounts.view_sales"), "can_inventory": user.has_perm("accounts.view_inventory")}

    if ctx["can_sales"]:
        sales = visible_sales(user)
        today_qs = sales.filter(created_at__gte=day_start(today), created_at__lt=next_day_start(today))
        month_qs = sales.filter(created_at__gte=day_start(today.replace(day=1)), created_at__lt=next_day_start(today))
        ctx.update(sales_today=_total(today_qs), transactions_today=today_qs.count(), sales_month=_total(month_qs),
                   recent_sales=sales[:8])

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

    ctx["total_products"] = Product.objects.filter(is_active=True).count()
    ctx["total_categories"] = Category.objects.filter(is_active=True).count()
    if user.has_perm("accounts.manage_customers"):
        ctx["total_customers"] = Customer.objects.filter(is_active=True).count()
    if user.has_perm("accounts.manage_suppliers"):
        ctx["total_suppliers"] = Supplier.objects.filter(is_active=True).count()

    if ctx["can_inventory"]:
        ctx["stock_status"] = stock_status_counts()
        ctx["expiring_count"] = expiring_levels(30, store_id).count()
        ctx["recent_movements"] = StockMovement.objects.select_related("variant", "variant__product", "variant__product__base_unit", "warehouse")[:8]
        if user.has_perm("accounts.view_cost_price"):
            ctx["valuation"] = inventory_valuation(store_id=store_id)

    if user.has_perm("accounts.manage_users"):
        ctx["system"] = {"active_users": User.objects.filter(is_active=True).count(),
                         "stores": Store.objects.filter(is_active=True).count(),
                         "warehouses": Warehouse.objects.filter(is_active=True).count()}
        
        # Promotions
    if user.has_perm("accounts.view_products"):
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
