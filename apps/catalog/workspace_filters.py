"""Product filters. Resolve identifiers against the selected business only."""
from django import forms
from django.db.models import F, OuterRef, Subquery, Sum, DecimalField, Value
from django.db.models.functions import Coalesce

from apps.core.inventory_overview_pilot import overview_visible
from apps.inventory.models import StockLevel
from .models import Category, Brand, Subcategory, Product, ProductVariant


def select(label, options):
    return forms.ChoiceField(label=label, required=False, choices=[("", "Any"), *options])


def many(label, rows):
    return forms.ModelMultipleChoiceField(label=label, required=False, queryset=rows)


def product_filters(request, workspace, rows, can_cost):
    business = workspace.business_id
    can_stock = overview_visible(request.user, workspace)
    form = forms.Form(request.GET)
    fields = form.fields
    children = Subcategory.objects.filter(category__business_entity_id=business).select_related("category")
    fields["category"] = many("Categories", Category.objects.filter(business_entity_id=business))
    fields["subcategory"] = many("Subcategories", children)
    fields["subcategory"].label_from_instance = lambda sub: f"{sub.category.name} › {sub.name}"
    fields["brand"] = many("Brands", Brand.objects.filter(business_entity_id=business))
    fields["featured"] = select("POS menu", [("yes", "Featured"), ("no", "Not featured")])
    fields["made_to_order"] = select("Fulfillment", [("yes", "Made to order"), ("no", "Stocked")])
    for key, label in (("expiry_tracking", "Expiry"), ("batch_tracking", "Batches")):
        fields[key] = select(label, [("tracked", "Tracked"), ("not_tracked", "Not tracked")])
    fields["tax_type"] = select("Tax", Product.TaxType.choices)
    for key, label in (("sc_pwd_eligible", "Senior / PWD"), ("bnpc_eligible", "BNPC")):
        fields[key] = select(label, [("yes", "Eligible"), ("no", "Not eligible")])
    for key, label in (("min_price", "Minimum price"), ("max_price", "Maximum price")):
        fields[key] = forms.DecimalField(label=label, required=False, min_value=0, max_digits=14, decimal_places=2)
    sorting = {"name": "name", "category": "category__name", "brand": "brand__name", "price": "listed_price"}
    if can_cost:
        sorting["cost"] = "listed_cost"
    if can_stock:
        fields["stock"] = select("Branch stock", [("in", "In stock"), ("low", "Low"), ("out", "Out of stock")])
        sorting["stock"] = "stock_total"
    fields["sort"] = select("Sort by", [(key, key.title()) for key in sorting])
    fields["direction"] = select("Direction", [("asc", "Ascending"), ("desc", "Descending")])
    for field in fields.values():
        field.widget.attrs["class"] = "form-select w-100 mw-100" if isinstance(field.widget, forms.Select) else "form-control"
        if isinstance(field.widget, forms.SelectMultiple):
            field.widget.attrs["data-filter-picker"] = field.label.lower()
    context = {"product_filters": form, "category_map": {
        str(pk): str(parent) for pk, parent in children.values_list("pk", "category_id")},
        "expanded": any(request.GET.get(k) for k in fields)}
    if not form.is_valid():
        return rows.none(), context
    data = form.cleaned_data
    if data["min_price"] is not None and data["max_price"] is not None and data["min_price"] > data["max_price"]:
        form.add_error("max_price", "Maximum price must be at least the minimum price.")
        return rows.none(), context
    for key in ("category", "subcategory", "brand"):
        if data[key]:
            rows = rows.filter(**{key + "__in": data[key]})
    if data["tax_type"]:
        rows = rows.filter(tax_type=data["tax_type"])
    for key, attr in (("featured", "featured"), ("made_to_order", "made_to_order"),
                      ("expiry_tracking", "track_expiry"), ("batch_tracking", "track_batches"),
                      ("sc_pwd_eligible", "is_sc_pwd_20_eligible"), ("bnpc_eligible", "is_bnpc_5_eligible")):
        if data[key]:
            rows = rows.filter(**{attr: data[key] in ("yes", "tracked")})
    sort = data["sort"] or "name"
    variant = ProductVariant.objects.filter(product_id=OuterRef("pk"), business_key=business, is_default=True).order_by("pk")
    if sort == "cost":
        rows = rows.annotate(listed_cost=Subquery(variant.values("cost_price")[:1]))
    if sort == "price" or data["min_price"] is not None or data["max_price"] is not None:
        rows = rows.annotate(listed_price=Subquery(variant.values("selling_price")[:1]))
        if data["min_price"] is not None:
            rows = rows.filter(listed_price__gte=data["min_price"])
        if data["max_price"] is not None:
            rows = rows.filter(listed_price__lte=data["max_price"])
    if can_stock and (data["stock"] or sort == "stock"):
        if data["stock"]:
            rows = rows.filter(made_to_order=False)
        totals = StockLevel.objects.filter(
            warehouse__store_id=workspace.branch_id, warehouse__is_active=True,
            variant__product_id=OuterRef("pk"), variant__business_key=business, variant__is_active=True,
        ).order_by().values("variant__product_id").annotate(total=Sum("quantity"))
        rows = rows.annotate(stock_total=Coalesce(Subquery(totals.values("total")), Value(0),
                                                   output_field=DecimalField(max_digits=20, decimal_places=3)))
        if data["stock"] == "in":
            rows = rows.filter(stock_total__gt=0)
        elif data["stock"] == "low":
            rows = rows.filter(stock_total__gt=0, stock_total__lte=F("reorder_level"))
        elif data["stock"] == "out":
            rows = rows.filter(stock_total__lte=0)
    direction = "-" if data["direction"] == "desc" else ""
    return rows.order_by(direction + sorting[sort], "pk"), context
