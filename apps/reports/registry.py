"""All reports. Each function returns a ReportData; the view handles filters, display and export."""
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Case, CharField, Value, When, DecimalField, ExpressionWrapper, F, Q, Sum, Count
from django.utils import timezone

from apps.catalog.business_scope import business_variants
from apps.catalog.models import ProductVariant
from apps.core.tables import format_qty
from apps.core.utils import day_start, next_day_start
from apps.expenses.models import Expense
from apps.inventory.models import StockMovement
from apps.inventory.selectors import expiring_levels, matching_stock, variant_stock_total
from apps.purchases.models import PurchaseOrder
from apps.purchases.selectors import annotate_order_balance, annotate_supplier_balance
from apps.sales.models import IngredientUsage, Payment, SaleItem, SaleItemAllocation, SaleReturnItem, WeighedPackage

ZERO = Decimal("0")
BIG = DecimalField(max_digits=30, decimal_places=8)


@dataclass
class ReportData:
    headers: list
    rows: list
    summary: list = field(default_factory=list)   # (label, value)
    chart: dict = None                             # {"labels": [...], "values": [...], "label": "..."}
    note: str = ""
    level_ids: list = field(default_factory=list)


@dataclass
class ReportDef:
    slug: str
    title: str
    group: str
    icon: str
    description: str
    func: object
    perms_any: tuple = ()
    perms_all: tuple = ()
    dates: bool = True
    options: tuple = ()   # (param name, label, ((value, label), ...))


def r2(value):
    return (value or ZERO).quantize(Decimal("0.01"))


def _range(start, end):
    return day_start(start), next_day_start(end)


def _sales(scope, start, end):
    s, e = _range(start, end)
    return scope.sales.filter(created_at__gte=s, created_at__lt=e)


def _returns(scope, start, end):
    s, e = _range(start, end)
    return scope.returns().filter(created_at__gte=s, created_at__lt=e)


# =================================================================== sales reports
def sales_summary(scope, start, end, params):
    period = params.get("period", "daily")
    if period in {"kitchen", "delays"}:
        from .kitchen import performance
        return performance(_sales(scope, start, end), int(params.get("target", 15)), period == "delays")
    buckets = defaultdict(lambda: {"label": "", "n": 0, "gross": ZERO, "disc": ZERO, "tax": ZERO, "total": ZERO, "refund": ZERO})

    def bucket(moment):
        d = timezone.localtime(moment).date()
        if period == "weekly":
            d = d - dt.timedelta(days=d.weekday())
            label = f"Week of {d:%b %d, %Y}"
        elif period == "monthly":
            d = d.replace(day=1)
            label = f"{d:%B %Y}"
        elif period == "annual":
            d = d.replace(month=1, day=1)
            label = str(d.year)
        else:
            label = f"{d:%a %b %d, %Y}"
        b = buckets[d]
        b["label"] = label
        return b

    for created, gross, disc, tax, total in _sales(scope, start, end).values_list(
            "created_at", "subtotal", "discount_total", "tax_total", "total"):
        b = bucket(created)
        b["n"] += 1
        b["gross"] += gross
        b["disc"] += disc
        b["tax"] += tax
        b["total"] += total
    for created, refund in _returns(scope, start, end).values_list("created_at", "refund_amount"):
        bucket(created)["refund"] += refund
    rows, labels, values = [], [], []
    for key in sorted(buckets):
        b = buckets[key]
        net = b["total"] - b["refund"]
        rows.append([b["label"], b["n"], r2(b["gross"]), r2(b["disc"]), r2(b["tax"]), r2(b["total"]), r2(b["refund"]), r2(net)])
        labels.append(b["label"])
        values.append(float(net))
    tot = lambda i: r2(sum((r[i] for r in rows), ZERO))
    return ReportData(
        ["Period", "Transactions", "Gross sales", "Discounts", "Tax", "Total billed", "Refunds", "Net after refunds"], rows,
        summary=[("Transactions", sum(r[1] for r in rows)), ("Total billed", tot(5)), ("Refunds", tot(6)), ("Net after refunds", tot(7))],
        chart={"labels": labels, "values": values, "label": "Net after refunds"},
        note="Refunds are shown in the period they were paid out. Total billed includes tax.")


def _sales_groups(scope, start, end, params, *, category=False):
    """Aggregate each side independently so multiple refunds never multiply sales."""
    sold = SaleItem.objects.filter(sale__in=_sales(scope, start, end))
    by_refund = params.get("basis") == "refund"

    def grouped(query, prefix):
        if not category:
            return query.values_list(*(prefix + field for field in ("sku", "product_name", "unit")))
        path = prefix + "variant__product__category__"
        label = F(path + "name")
        if getattr(scope, "reviewed_reports", False):
            label = Case(When(**{path + "business_entity_id": scope.business_id}, then=label),
                         default=Value("Unassigned"), output_field=CharField())
        return query.annotate(report_category=label).values_list("report_category")

    groups = {}
    quantity = Count("pk") if category else Sum("quantity")
    for *key, qty, net, returned, credit in grouped(sold, "").annotate(
            sold_qty=quantity, revenue=Sum("net_amount"), returned=Sum("returned_quantity"),
            credit=Sum("refunded_net")).order_by():
        groups[tuple(key)] = [qty, net, ZERO if by_refund else returned, ZERO if by_refund else credit]
    if by_refund:
        refunds = SaleReturnItem.objects.filter(sale_return__in=_returns(scope, start, end))
        for *key, qty, net in grouped(refunds, "sale_item__").annotate(
                returned=Sum("quantity"), credit=Sum("net_amount")).order_by():
            values = groups.setdefault(tuple(key), [0, ZERO, ZERO, ZERO])
            values[2:] = [qty, net]
    return sorted(groups.items(), key=lambda pair: (-pair[1][1], tuple(map(str, pair[0]))))


def _return_note(params):
    if params.get("basis") == "refund":
        return "Returns use the refund date. A refund for an earlier sale can make this period negative."
    return "Returns include all refunds against sales made in the selected period, even those issued later."


def sales_by_product(scope, start, end, params):
    rows = [[*key, qty, returned, r2(net), r2(net - credit)]
            for key, (qty, net, returned, credit) in _sales_groups(scope, start, end, params)]
    return ReportData(["SKU", "Product", "Unit", "Qty sold", "Qty returned", "Net sales (excl. tax)", "Net after returns"], rows,
                      summary=[("Products sold", sum(r[3] > 0 for r in rows)),
                               ("Net sales", r2(sum(r[5] for r in rows))),
                               ("Net after returns", r2(sum(r[6] for r in rows)))],
                      note=_return_note(params))


def sales_by_category(scope, start, end, params):
    rows = [[key[0], count, r2(net), r2(net - credit)]
            for key, (count, net, _, credit) in _sales_groups(scope, start, end, params, category=True)]
    return ReportData(["Category", "Lines sold", "Net sales (excl. tax)", "Net after returns"], rows,
                      summary=[("Net after returns", r2(sum(r[3] for r in rows)))],
                      note=_return_note(params),
                      chart={"labels": [r[0] for r in rows], "values": [float(r[3]) for r in rows], "label": "Net after returns"})


def sales_by_cashier(scope, start, end, params):
    rows_qs = (_sales(scope, start, end).values("cashier__username").annotate(n=Count("id"), billed=Sum("total"), disc=Sum("discount_total")).order_by("-billed"))
    rows = [[r["cashier__username"] or "(removed user)", r["n"], r2(r["billed"]), r2(r["disc"]),
             r2((r["billed"] or ZERO) / r["n"]) if r["n"] else ZERO] for r in rows_qs]
    return ReportData(["Cashier", "Transactions", "Total billed", "Discounts given", "Average sale"], rows)


def sales_by_payment(scope, start, end, params):
    rows_qs = (Payment.objects.filter(sale__in=_sales(scope, start, end)).values("method")
               .annotate(n=Count("id"), total=Sum("amount")).order_by("-total"))
    labels = dict(Payment.Method.choices)
    rows = [[labels.get(r["method"], r["method"]), r["n"], r2(r["total"])] for r in rows_qs]
    return ReportData(["Payment method", "Payments", "Amount applied to sales"], rows,
                      summary=[("Total collected", r2(sum((r[2] for r in rows), ZERO)))],
                      chart={"labels": [r[0] for r in rows], "values": [float(r[2]) for r in rows], "label": "Amount"})


# =================================================================== inventory reports
def _inventory_variants(scope):
    rows = ProductVariant.objects.filter(product__made_to_order=False, product__business_entity_id=scope.business_id)
    if getattr(scope, "reviewed_reports", False):
        return business_variants(rows, scope.business_id)
    return rows


def _stock_rows(scope, level):
    qs = (_inventory_variants(scope).filter(is_active=True, product__is_active=True)
          .select_related("product", "product__category", "product__base_unit")
          .annotate(qty=variant_stock_total(warehouses=scope.warehouses)).order_by("product__name"))
    if level == "low":
        qs = qs.filter(qty__gt=0, qty__lte=F("product__reorder_level"))
    elif level == "out":
        qs = qs.filter(qty__lte=0)
    return qs


def stock_current(scope, start, end, params):
    rows = [[v.sku, v.display_name, v.product.category.name, v.qty, v.product.base_unit.abbreviation, v.product.reorder_level]
            for v in _stock_rows(scope, None)]
    return ReportData(["SKU", "Product", "Category", "In stock", "Unit", "Reorder level"], rows, summary=[("Items", len(rows))])


def low_stock(scope, start, end, params):
    rows = [[v.sku, v.display_name, v.qty, v.product.base_unit.abbreviation, v.product.reorder_level] for v in _stock_rows(scope, "low")]
    return ReportData(["SKU", "Product", "In stock", "Unit", "Reorder level"], rows, summary=[("Low-stock items", len(rows))])


def out_of_stock(scope, start, end, params):
    rows = [[v.sku, v.display_name, v.product.category.name, v.qty, v.product.base_unit.abbreviation] for v in _stock_rows(scope, "out")]
    return ReportData(["SKU", "Product", "Category", "In stock", "Unit"], rows, summary=[("Out-of-stock items", len(rows))])


def inventory_valuation(scope, start, end, params):
    rows, total = [], ZERO
    for v in _stock_rows(scope, None):
        if v.qty > 0:
            value = r2(v.qty * v.cost_price)
            total += value
            rows.append([v.sku, v.display_name, v.qty, v.product.base_unit.abbreviation, v.cost_price, value])
    return ReportData(["SKU", "Product", "In stock", "Unit", "Cost per unit", "Value at cost"], rows,
                      summary=[("Total inventory value", total)],
                      note="Valued at each product's moving-average cost, not at selling price.")


def _movement_query(scope, qs):
    if getattr(scope, "reviewed_reports", False):
        qs = qs.filter(variant__in=_inventory_variants(scope))
    return qs.filter(matching_stock(), warehouse__in=scope.warehouses).select_related(
        "warehouse", "variant", "variant__product", "variant__product__base_unit", "created_by")


def movement_values(qs):
    return [[m.created_at, m.warehouse.name, m.variant.sku, m.variant.display_name, m.get_movement_type_display(), m.quantity,
             m.variant.product.base_unit.abbreviation, m.balance_after, m.reference_label, m.created_by.username if m.created_by else "", m.note]
            for m in qs.iterator(chunk_size=500)]


MOVEMENT_HEADERS = ["When", "Location", "SKU", "Product", "Type", "Change", "Unit", "Balance", "Reference", "By", "Note"]


def movement_query(scope, start, end):
    s, e = _range(start, end)
    return _movement_query(scope, StockMovement.objects.filter(created_at__gte=s, created_at__lt=e))


def stock_movements(scope, start, end, params):
    return ReportData(MOVEMENT_HEADERS, movement_values(movement_query(scope, start, end)))


def damaged_products(scope, start, end, params):
    s, e = _range(start, end)
    qs = StockMovement.objects.filter(created_at__gte=s, created_at__lt=e,
                                      movement_type__in=[StockMovement.Type.DAMAGED, StockMovement.Type.EXPIRED])
    rows = movement_values(_movement_query(scope, qs))
    return ReportData(MOVEMENT_HEADERS, rows, summary=[("Entries", len(rows))])


def expiring_report(scope, start, end, params):
    days = int(params.get("days") or 60)
    today = timezone.localdate()
    levels = expiring_levels(days, today=today).filter(warehouse__in=scope.warehouses)
    if getattr(scope, "reviewed_reports", False):
        levels = levels.filter(variant__in=_inventory_variants(scope))
    rows = [[l.variant.sku, l.variant.display_name, l.warehouse.name, l.batch.batch_number, l.batch.expiry_date,
             (l.batch.expiry_date - today).days, l.quantity, l.variant.product.base_unit.abbreviation, l.quarantined]
            for l in levels]
    return ReportData(["SKU", "Product", "Location", "Batch", "Expiry date", "Days left", "On hand", "Unit", "Quarantined"], rows,
                      summary=[("Batches", len(rows))], level_ids=[level.pk for level in levels],
                      note="On hand includes quarantined units. Only units outside quarantine are eligible for sale on the expiry date. Negative days in exports indicate expired batches.")


# =================================================================== purchase reports
def purchase_history(scope, start, end, params):
    orders = scope.purchase_records if hasattr(scope, "purchase_records") else scope.purchases.orders()
    if params.get("status"):
        orders = orders.filter(status=params["status"])
    qs = orders.filter(order_date__range=(start, end)).select_related("supplier", "warehouse")
    rows = [[p.number, p.supplier.name, p.order_date, p.get_status_display(), p.subtotal, p.discount_amount, p.tax_amount, p.total] for p in qs]
    return ReportData(["Order", "Supplier", "Order date", "Status", "Subtotal", "Discount", "Tax", "Total"], rows,
                      summary=[("Orders", len(rows)), ("Ordered value", r2(sum((p.total for p in qs if p.status != PurchaseOrder.Status.CANCELLED), ZERO)))],
                      note="Ordered value excludes cancelled orders.")


def supplier_purchases(scope, start, end, params):
    s, e = _range(start, end)
    receipts = scope.purchase_records if hasattr(scope, "purchase_records") else scope.purchases.receipts()
    qs = (receipts.filter(received_at__gte=s, received_at__lt=e)
          .values("purchase_order__supplier_id", "purchase_order__supplier__name")
          .annotate(n=Count("id"), received=Sum("total")).order_by("-received", "purchase_order__supplier_id"))
    rows = [[r["purchase_order__supplier__name"], r["n"], r2(r["received"])] for r in qs]
    return ReportData(["Supplier", "Deliveries received", "Value received"], rows,
                      summary=[("Total received", r2(sum((r[2] for r in rows), ZERO)))])


def branch_supplier_balances(orders, balance):
    # A credit on one order cannot settle a different order automatically.
    groups = {}
    for order in annotate_order_balance(orders).select_related("supplier").order_by("supplier__name", "supplier_id"):
        row = groups.setdefault(order.supplier_id, [
            order.supplier.name, order.supplier.get_payment_terms_display(), ZERO, ZERO, ZERO, ZERO, ZERO,
        ])
        row[2] += order.received_sum
        row[3] += order.paid_sum
        row[4] += order.credit_sum
        row[5] += max(order.order_due, ZERO)
        row[6] += max(-order.order_due, ZERO)
    rows = [r for r in groups.values() if balance == "all" or
            (balance == "due" and r[5]) or (balance == "credit" and r[6]) or
            (balance == "settled" and not r[5] and not r[6])]
    rows.sort(key=lambda r: -r[5])
    return ReportData(
        ["Supplier", "Terms", "Received", "Paid", "Returns", "Order balances due", "Order credits"],
        [[*row[:2], *(r2(value) for value in row[2:])] for row in rows],
        summary=[("Suppliers", len(rows)), ("Due", r2(sum((r[5] for r in rows), ZERO))),
                 ("Credits", r2(sum((r[6] for r in rows), ZERO)))],
        note="Selected branch only. Includes partially and fully received orders. Payments and returns without an order "
             "are excluded. Credits on other orders are shown separately.")


def supplier_balances(scope, start, end, params):
    if hasattr(scope, "purchase_records"):
        return branch_supplier_balances(scope.purchase_records, params["balance"])
    qs = annotate_supplier_balance(scope.purchases.suppliers, scope=scope.purchases).filter(balance__gt=0).order_by("-balance")
    rows = [[s.name, s.get_payment_terms_display(), s.received_sum, s.paid_sum, s.returned_sum, s.balance] for s in qs]
    return ReportData(["Supplier", "Terms", "Received", "Paid", "Returned (credit)", "Balance owing"], rows,
                      summary=[("Total owing to suppliers", r2(sum((r[5] for r in rows), ZERO)))],
                      note="Balances cover all branches of this business as of today.")


# =================================================================== financial report
def _expenses(scope, start, end, category=None):
    rows = Expense.objects.filter(store__in=scope.stores, expense_date__range=(start, end))
    if scope.business_id is not None:
        rows = rows.filter(category__business_entity_id=scope.business_id)
    return rows.filter(category_id=category) if category else rows


def expense_summary(scope, start, end, params):
    from django.db.models.functions import TruncMonth, TruncWeek

    period = params.get("period", "daily")
    bucket = {"daily": F("expense_date"), "weekly": TruncWeek("expense_date"),
              "monthly": TruncMonth("expense_date")}[period]
    groups = (_expenses(scope, start, end, params.get("category")).values(period=bucket)
              .annotate(entries=Count("pk"), spent=Sum("amount")).order_by("period"))
    pattern = {"daily": "%Y-%m-%d", "weekly": "Week of %Y-%m-%d", "monthly": "%Y-%m"}[period]
    rows = [[g["period"].strftime(pattern), g["entries"], r2(g["spent"])] for g in groups]
    return ReportData(["Period", "Entries", "Expenses"], rows,
                      summary=[("Entries", sum(row[1] for row in rows)),
                               ("Expenses", r2(sum(row[2] for row in rows)))],
                      note="Grouped by expense date. Weeks start on Monday. Only dates in the selected range count.")


def expenses_by_category(scope, start, end, params):
    groups = (_expenses(scope, start, end, params.get("category")).values("category_id", "category__name")
              .annotate(entries=Count("pk"), spent=Sum("amount")).order_by("-spent", "category__name"))
    total = r2(sum(g["spent"] for g in groups))
    rows = [[g["category__name"], g["entries"], r2(g["spent"]),
             r2(g["spent"] * 100 / total) if total else r2(ZERO)] for g in groups]
    return ReportData(["Category", "Entries", "Expenses", "Share (%)"], rows,
                      summary=[("Categories", len(rows)), ("Expenses", total)],
                      note="Share is calculated from the filtered total. Historical expenses include inactive categories.")


def menu_results(scope, start, end, *, usage_only):
    """Aggregate receipts, refunds and stock movements separately to avoid multiplying sales by lots."""
    from django.db.models import Exists, OuterRef

    fields = ("variant_id", "sku", "product_name", "unit")
    sold = SaleItem.objects.filter(sale__in=_sales(scope, start, end), needs_preparation=True)
    usage = IngredientUsage.objects.filter(
        item__in=sold, movement__warehouse_id=F("item__sale__warehouse_id"),
        movement__variant__product__business_entity_id=scope.business_id,
    )
    parts = usage.values(
        *("item__" + f for f in fields), "movement__variant_id", "movement__variant__sku",
        "movement__variant__product__name", "movement__variant__product__base_unit__abbreviation",
    ).annotate(
        used=Sum("quantity"),
        cost=Sum(ExpressionWrapper(F("quantity") * F("unit_cost"), output_field=BIG)),
        unpriced=Count("pk", filter=Q(unit_cost__lte=0)),
    ).order_by("item__product_name", "item__sku", "movement__variant__sku")
    costs = defaultdict(Decimal)
    incomplete = set()
    rows = []
    for part in parts:
        key = tuple(part["item__" + f] for f in fields)
        costs[key] += part["cost"]
        if part["unpriced"]:
            incomplete.add(key)
        if usage_only:
            rows.append([key[1], key[2], part["movement__variant__sku"], part["movement__variant__product__name"],
                         format_qty(part["used"]), part["movement__variant__product__base_unit__abbreviation"],
                         r2(part["cost"]), "Check cost" if part["unpriced"] else "Recorded"])
    if usage_only:
        return ReportData(
            ["Menu SKU", "Menu item", "Ingredient SKU", "Ingredient", "Used", "Unit", "Recorded cost", "Status"],
            rows, summary=[("Menu items with usage", len(costs)), ("Recorded ingredient cost", r2(sum(costs.values())))],
            note="Stock deducted at checkout, including extras and split batches. Refunds do not restore consumed ingredients. "
                 "Items without recorded usage are listed in Menu profitability.")

    # Count each line once, even when a recipe uses several ingredients or batches.
    linked = usage.filter(item_id=OuterRef("pk"))
    sales = sold.values(*fields).annotate(
        qty=Sum("quantity"), revenue=Sum("net_amount"), missing=Count("pk", filter=~Exists(linked)),
    ).order_by()
    refunds = SaleReturnItem.objects.filter(
        sale_return__in=_returns(scope, start, end), sale_item__needs_preparation=True,
    ).values(*("sale_item__" + f for f in fields)).annotate(qty=Sum("quantity"), amount=Sum("net_amount")).order_by()
    totals = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for line in sales:
        key = tuple(line[f] for f in fields)
        totals[key] = [line["qty"], ZERO, line["revenue"]]
        if line["missing"]:
            incomplete.add(key)
    for line in refunds:
        key = tuple(line["sale_item__" + f] for f in fields)
        totals[key][1] += line["qty"]
        totals[key][2] -= line["amount"]

    def margin(profit, net):
        return f"{r2(profit * 100 / net)}%" if profit is not None and net > 0 else "—"

    revenue = expense = ZERO
    for key, (qty, returned, net) in totals.items():
        cost = costs[key]
        profit = None if key in incomplete else r2(net - cost)
        if profit is not None:
            revenue += net
            expense += cost
        rows.append([key[1], key[2], format_qty(qty), key[3], format_qty(returned), r2(net),
                     r2(cost / qty) if qty and profit is not None else None, r2(cost),
                     profit, margin(profit, net), "Check recipe / cost" if profit is None else "Recorded"])
    rows.sort(key=lambda row: (row[8] is None, -(row[8] or ZERO), row[1], row[0]))
    return ReportData(
        ["SKU", "Menu item", "Sold", "Unit", "Refunded", "Net sales", "Avg cost / unit", "Recorded cost",
         "Gross profit", "Margin", "Status"], rows,
        summary=[("Net sales with known costs", r2(revenue)), ("Gross profit", r2(revenue - expense)),
                 ("Gross margin", margin(revenue - expense, revenue)), ("Items to review", len(incomplete))],
        note="Made-to-order sales after discounts and before tax. Sizes and extras are combined per menu SKU. "
             "Refunds reduce sales on the refund date. Costs stay on the sale date. "
             "Items with missing usage or zero-cost ingredients are excluded from profit and summary amounts.")


def cost_sources(sales, returns):
    """Ledger amounts and branch keys shared by both financial views."""
    return (
        (SaleItemAllocation.objects.filter(item__sale__in=sales), "item__sale__store_id",
         ExpressionWrapper(F("base_quantity") * F("item__unit_cost"), output_field=BIG)),
        (IngredientUsage.objects.filter(item__sale__in=sales), "item__sale__store_id",
         ExpressionWrapper(F("quantity") * F("unit_cost"), output_field=BIG)),
        (SaleReturnItem.objects.filter(sale_return__in=returns), "sale_return__sale__store_id",
         ExpressionWrapper(-F("restocked_base_quantity") * F("sale_item__unit_cost"), output_field=BIG)),
        (WeighedPackage.objects.filter(matching_stock(), sale_item__sale__in=sales,
            variant_id=F("sale_item__variant_id"), warehouse_id=F("sale_item__sale__warehouse_id")),
         "sale_item__sale__store_id", F("packaging_cost")),
    )


def loss_sources(business, ids, start, end):
    """Only posted movements and consumed wrappers. A voided misprint has no cost."""
    begin, finish = _range(start, end)
    scope = dict(warehouse__store_id__in=ids, warehouse__store__business_entity_id=business,
                 variant__in=business_variants(ProductVariant.objects.all(), business))
    movements = StockMovement.objects.filter(matching_stock(), **scope, movement_type__in=["damaged", "expired"],
                                             quantity__lt=0, created_at__gte=begin, created_at__lt=finish)
    packs = WeighedPackage.objects.filter(matching_stock(), **scope, sale_item__isnull=True,
        closed_at__gte=begin, closed_at__lt=finish, packaging_cost__gt=0,
        disposition__in=["returned", "unpacked", "damaged", "written_off", "reweighed"])
    return ((movements, ExpressionWrapper(-F("quantity") * F("unit_cost"), output_field=BIG)),
            (packs, F("packaging_cost")))


def loss_totals(business, ids, start, end):
    total, missing = ZERO, 0
    for qs, amount in loss_sources(business, ids, start, end):
        values = qs.aggregate(total=Sum(amount), known=Count(amount), entries=Count("pk"))
        total += values["total"] or ZERO
        missing += values["entries"] - values["known"]
    return r2(total), missing


def product_results(scope, start, end, sales, returns):
    # Sum each ledger independently. Joining allocations, returns and ingredients
    # in one query would multiply a line split over several lots.
    totals = defaultdict(lambda: defaultdict(lambda: ZERO))

    def add(qs, key, field, amount):
        for pk, value in qs.order_by().values(key).annotate(sub=Sum(amount)).values_list(key, "sub"):
            totals[pk][field] += value or ZERO

    add(SaleItem.objects.filter(sale__in=sales), "variant_id", "sales", "net_amount")
    add(SaleReturnItem.objects.filter(sale_return__in=returns), "sale_item__variant_id", "refund", "net_amount")
    for qs, _, amount in cost_sources(sales, returns):
        if qs.model is WeighedPackage:
            add(qs, "variant_id", "packaging", amount)
        else:
            key = "sale_item__variant_id" if qs.model is SaleReturnItem else "item__variant_id"
            add(qs, key, "cost", amount)
    missing = set()
    for qs, amount in loss_sources(scope.business_id, scope.stores, start, end):
        add(qs, "variant_id", "loss", amount)
        if qs.model is StockMovement:
            missing.update(qs.filter(unit_cost=None).values_list("variant_id", flat=True))
    variants = business_variants(ProductVariant.objects.select_related("product__category"), scope.business_id)
    rows = []
    for v in variants.filter(pk__in=totals.keys()).order_by("sku", "pk"):
        values = totals[v.pk]
        revenue = r2(values["sales"] - values["refund"])
        cost, packaging, loss = (r2(values[k]) for k in ("cost", "packaging", "loss"))
        contribution = revenue - cost - packaging - loss
        margin = f"{contribution * 100 / revenue:.2f}%" if revenue > 0 else "—"
        rows.append([v.sku, v.display_name, str(v.product.category or "Unclassified"), revenue, cost,
                     packaging, loss, contribution, "Missing loss cost" if v.pk in missing else margin])
    return ReportData(["SKU", "Product", "Category", "Net sales", "Stock and ingredients", "Packaging",
                       "Posted losses", "Contribution", "Margin"], rows,
        note="Contribution excludes general operating expenses. Costs use recorded values. "
             "Check missing loss costs and zero costs before relying on margins. "
             "Refunds reverse only restocked stock costs. Discarded wrappers appear in posted losses.")


def operating_results(sold_net, refund_net, cost, expenses):
    revenue = r2(sold_net - r2(refund_net))
    gross_profit = r2(revenue - r2(cost))
    expenses = r2(expenses)
    return revenue, gross_profit, expenses, r2(gross_profit - expenses)


def profit_and_loss(scope, start, end, params):
    if params.get("breakdown") == "products":
        return product_results(scope, start, end, _sales(scope, start, end), _returns(scope, start, end))
    if params.get("breakdown") in {"menu", "ingredients"}:
        return menu_results(scope, start, end, usage_only=params["breakdown"] == "ingredients")
    sales = _sales(scope, start, end)
    returns = _returns(scope, start, end)
    s = sales.aggregate(gross=Sum("subtotal"), disc=Sum("discount_total"), tax=Sum("tax_total"), total=Sum("total"))
    r = returns.aggregate(refund=Sum("refund_amount"), net=Sum("refund_net"), tax=Sum("refund_tax"))
    sold_net = SaleItem.objects.filter(sale__in=sales).aggregate(n=Sum("net_amount"))["n"] or ZERO
    cogs = r2(sum(qs.aggregate(c=Sum(amount))["c"] or ZERO for qs, _, amount in cost_sources(sales, returns)))
    expenses = _expenses(scope, start, end).aggregate(t=Sum("amount"))["t"] or ZERO

    gross, disc, tax, total = (r2(s[k]) for k in ("gross", "disc", "tax", "total"))
    refund, refund_net, refund_tax = r2(r["refund"]), r2(r["net"]), r2(r["tax"])
    losses, missing = loss_totals(scope.business_id, scope.stores, start, end)
    net_sales, gross_profit, expenses, net_profit = operating_results(sold_net, refund_net, cogs, expenses + losses)
    rows = [
        ["Gross sales (price x quantity, before discounts)", gross],
        ["Less: discounts given", -disc],
        ["Add: tax charged on top of prices (if any)", r2(total - (gross - disc))],
        ["Total billed to customers", total],
        ["Less: refunds paid out", -refund],
        ["Net billed after refunds (NOT profit)", r2(total - refund)],
        ["Less: tax included in those sales", -r2(tax - refund_tax)],
        ["NET SALES / REVENUE (excluding tax)", net_sales],
        ["Less: cost of goods sold", -cogs],
        ["GROSS PROFIT", gross_profit],
        ["Less: posted damage, expiry and discarded packaging", -losses],
        ["Less: other operating expenses", losses - expenses],
        ["NET OPERATING PROFIT", net_profit],
    ]
    return ReportData(["Line", "Amount"], rows,
                      summary=[("Net sales (revenue)", net_sales), ("Gross profit", gross_profit),
                               ("Expenses", expenses), ("Net operating profit", net_profit)],
                      note="Net billed after refunds is not profit and may differ from actual cash collections. "
                           "Revenue is net of discounts, refunds and tax. Gross profit = revenue - cost of goods sold. "
                           "Net operating profit = gross profit - expenses. Sales costs include recorded packaging. "
                           "Do not enter posted losses again as expenses."
                           + (f" Incomplete totals. {missing} losses lack cost." if missing else ""))


REPORTS = [
    ReportDef("sales-summary", "Sales summary", "Sales", "fa-chart-column",
              "Sales by period, kitchen performance and delayed orders.", sales_summary,
              perms_any=("accounts.view_reports",), options=(("period", "View", (
                  ("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"), ("annual", "Annual"),
                  ("kitchen", "Kitchen performance"), ("delays", "Delayed orders"))),)),
    ReportDef("sales-by-product", "Sales by product", "Sales", "fa-box-open", "What sold, and how much.", sales_by_product, perms_any=("accounts.view_reports",)),
    ReportDef("sales-by-category", "Sales by category", "Sales", "fa-tags", "Sales grouped by product category.", sales_by_category, perms_any=("accounts.view_reports",)),
    ReportDef("sales-by-cashier", "Sales by cashier", "Sales", "fa-user", "Transactions and totals per cashier.", sales_by_cashier, perms_any=("accounts.view_reports",)),
    ReportDef("sales-by-payment", "Sales by payment method", "Sales", "fa-credit-card", "Cash, cards and e-wallets.", sales_by_payment, perms_any=("accounts.view_reports",)),
    ReportDef("stock-current", "Current stock", "Inventory", "fa-boxes-stacked", "Stock on hand for every product.", stock_current, perms_any=("accounts.view_reports",), dates=False),
    ReportDef("low-stock", "Low-stock products", "Inventory", "fa-triangle-exclamation", "At or below the reorder level.", low_stock, perms_any=("accounts.view_reports",), dates=False),
    ReportDef("out-of-stock", "Out-of-stock products", "Inventory", "fa-ban", "Products with no stock.", out_of_stock, perms_any=("accounts.view_reports",), dates=False),
    ReportDef("inventory-valuation", "Inventory valuation", "Inventory", "fa-scale-balanced", "Stock value at cost.", inventory_valuation,
              perms_all=("accounts.view_reports", "accounts.view_cost_price"), dates=False),
    ReportDef("stock-movements", "Stock movements", "Inventory", "fa-arrow-right-arrow-left", "Every ledger entry in the period.", stock_movements, perms_any=("accounts.view_reports",)),
    ReportDef("expiring", "Expiring products", "Inventory", "fa-hourglass-half", "Batches that are expired or close to expiry.", expiring_report,
              perms_any=("accounts.view_reports",), dates=False,
              options=(("days", "Within", (("30", "30 days"), ("60", "60 days"), ("90", "90 days"), ("180", "180 days"))),)),
    ReportDef("damaged", "Damaged and expired goods", "Inventory", "fa-heart-crack", "Stock written off as damaged or expired.", damaged_products, perms_any=("accounts.view_reports",)),
    ReportDef("purchase-history", "Purchase history", "Purchases", "fa-file-invoice", "Purchase orders in the period.", purchase_history,
              perms_any=("accounts.view_financial_reports", "accounts.manage_purchases")),
    ReportDef("supplier-purchases", "Purchases by supplier", "Purchases", "fa-industry", "Value of goods received per supplier.", supplier_purchases,
              perms_any=("accounts.view_financial_reports", "accounts.manage_purchases")),
    ReportDef("supplier-balances", "Outstanding supplier balances", "Purchases", "fa-hand-holding-dollar", "What you still owe suppliers.", supplier_balances,
              perms_any=("accounts.view_financial_reports", "accounts.manage_purchases"), dates=False),
    ReportDef("expense-summary", "Expense summary", "Financial", "fa-calendar-days",
              "Track spending by day, week or month.", expense_summary,
              perms_any=("accounts.view_financial_reports",),
              options=(("period", "Group by", (("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"))),)),
    ReportDef("expenses-by-category", "Expenses by category", "Financial", "fa-chart-pie",
              "Compare category totals and shares of spending.", expenses_by_category,
              perms_any=("accounts.view_financial_reports",)),
    ReportDef("profit-and-loss", "Profit and loss", "Financial", "fa-sack-dollar", "Operating results, menu profitability and ingredient usage.", profit_and_loss,
              options=(("breakdown", "View", (("summary", "Operating results"), ("products", "Product profitability"), ("menu", "Menu profitability"),
                                               ("ingredients", "Ingredient usage"))),),
              perms_any=("accounts.view_financial_reports",)),
]
BY_SLUG = {r.slug: r for r in REPORTS}


def allowed(user, report):
    if report.slug in {"expense-summary", "expenses-by-category"}:
        return False  # These pages require workspace permissions.
    if report.perms_all and not all(user.has_perm(p) for p in report.perms_all):
        return False
    return not report.perms_any or any(user.has_perm(p) for p in report.perms_any)
