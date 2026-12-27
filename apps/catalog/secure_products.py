"""Opt-in live catalog. No legacy permission or tenant fallback."""
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q, F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import add_never_cache_headers

from apps.audit_logs import services as audit
from apps.core.action_registry import CATALOG, action_for
from apps.core.authorization_scope import valid_scope_id
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.crud import render_list
from apps.core.forms import BootstrapFormMixin
from apps.core.lifecycle import blocked, reason
from apps.core.models import PageRoute
from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.tables import Column, choice_filter
from apps.stores.business_workspace_session import current_workspace

from .forms import SubcategoryChoice
from .models import Product, ProductVariant, ProductBarcode, Subcategory, Category, Brand
from .services import generate_sku

PAGE = "catalog.products"
LIST = "catalog:product_list"
REVIEWED = {
    LIST: ("GET", "HEAD"),
    "catalog:product_detail": ("GET", "HEAD"),
    "catalog:product_create": ("GET", "HEAD", "POST"),
    "catalog:product_edit": ("GET", "HEAD", "POST"),
    "catalog:product_toggle": ("POST",),
    "catalog:variant_create": ("GET", "HEAD", "POST"),
}

# Product-level fields, not ownership or lifecycle. On edit, preserve existing
# units, tracking, tax and identifiers until their dependent workflows are reviewed.
EDIT_FIELDS = ("name", "description", "category", "subcategory", "brand")
CREATE_FIELDS = EDIT_FIELDS + (
    "base_unit", "purchase_unit", "selling_unit", "tax_type", "is_sc_pwd_20_eligible", "is_bnpc_5_eligible",
    "min_stock_level", "reorder_level", "track_batches", "track_expiry",
)


def enabled():
    return getattr(settings, "ERP_CATALOG_PRODUCTS_PILOT_ENABLED", False) is True


def _contract(action):
    return action_for(CATALOG, "products", action)


def _synchronized(route):
    return PageRoute.objects.filter(
        route_name=route, slug="", page_id=PAGE,
        page__is_active=True, page__module_id=CATALOG,
    ).exists()


def _allowed(actor, workspace, *contracts):
    return resolve_combined_actions(
        actor=actor, business_id=workspace.business_id,
        branch_id=workspace.branch_id, page_key=PAGE, contracts=contracts,
    ).granted


def products_visible(actor, workspace):
    return bool(
        enabled() and workspace and workspace.branch_id and
        _synchronized(LIST) and _allowed(actor, workspace, _contract("view"))
    )


def _button(request, workspace, route, action):
    return _synchronized(route) and _allowed(
        request.user, workspace, _contract("view"), _contract(action),
    )


def protect_catalog_route(legacy, name):
    """Preserve existing URL names. When enabled, deny all unreviewed routes."""
    route = f"catalog:{name}"

    @login_required
    def dispatch(request, *args, **kwargs):
        from apps.core import catalog_config
        if catalog_config.enabled() and route in catalog_config.ROUTES:
            return catalog_config.dispatch(request, route, args, kwargs)
        if name == "variant_create" and not catalog_config.enabled():
            raise PermissionDenied
        match = getattr(request, "resolver_match", None)
        if (
            route not in REVIEWED or request.method not in REVIEWED[route]
            or match is None or match.view_name != route or args
        ):
            raise PermissionDenied("Unreviewed catalog operation.")
        pk = kwargs.get("pk")
        expected_pk = name in {"product_detail", "product_edit", "product_toggle", "variant_create"}
        if (expected_pk and (set(kwargs) != {"pk"} or not valid_scope_id(pk))
                or not expected_pk and kwargs):
            raise PermissionDenied("Invalid catalog record scope.")
        # Do not accept a request-supplied business, branch or warehouse.
        for key in ("business", "business_id", "business_entity", "business_entity_id",
                    "store", "store_id", "branch", "branch_id", "warehouse", "warehouse_id"):
            if key in request.GET or key in request.POST:
                raise PermissionDenied("Catalog scope comes from the selected workspace.")

        workspace = current_workspace(request.user, request.session)
        if workspace is None or workspace.branch_id is None:
            raise PermissionDenied("Select an assigned operational branch.")
        if request.method == "POST":
            if request.POST.getlist("workspace_revision") != [workspace.revision]:
                raise PermissionDenied("Workspace changed. Reopen the form.")

        contracts = [_contract("view")]
        if route != "catalog:product_toggle":
            contract = action_for_route(route, request.method)
            if contract is None:
                raise PermissionDenied("Unregistered catalog action.")
            if contract not in contracts:
                contracts.append(contract)

        with authorized_runtime_transaction(
            actor=request.user, business_id=workspace.business_id,
            branch_id=workspace.branch_id, page_key=PAGE, contracts=tuple(contracts),
        ):
            if not _synchronized(route) or (route != LIST and not _synchronized(LIST)):
                raise PermissionDenied("Catalog route unavailable.")
            validated = require_operational_workspace(request, revision=workspace.revision)
            if validated != workspace:
                raise PermissionDenied("Operational workspace changed.")
            response = HANDLERS[name](request, validated, **kwargs)
            add_never_cache_headers(response)
            return response

    @wraps(legacy)
    def guarded(request, *args, **kwargs):
        if not enabled():
            # The legacy catalog is global. Never expose business-owned setup through it.
            from .models import Category, Brand, UnitOfMeasurement
            if any(m.objects.filter(business_entity__isnull=False).exists()
                   for m in (Category, Brand, UnitOfMeasurement)):
                raise PermissionDenied("Business-owned setup requires the workspace catalog.")
            return legacy(request, *args, **kwargs)
        return dispatch(request, *args, **kwargs)

    return guarded


def _products(workspace):
    business = workspace.business_id
    return Product.objects.filter(
        Q(category__business_entity_id=business) | Q(category__business_entity__isnull=True),
        Q(brand__business_entity_id=business) | Q(brand__business_entity__isnull=True),
        Q(subcategory__isnull=True) | Q(subcategory__category_id=F("category_id")),
        business_entity_id=business)


def product_list(request, workspace):
    qs = _products(workspace).select_related("category", "brand", "base_unit")
    qs = qs.prefetch_related(Prefetch(
        "variants", queryset=ProductVariant.objects.filter(is_default=True),
        to_attr="prefetched_default",
    ))
    q = request.GET.get("q", "").strip()[:200]
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(brand__name__icontains=q)
            | Q(variants__sku__icontains=q) | Q(variants__barcodes__code__icontains=q)
        ).distinct()
    status = request.GET.get("status", "active")
    if status != "all":
        qs = qs.filter(is_active=status != "archived")
    can_detail = _synchronized("catalog:product_detail")
    columns = [
        Column("SKU", "default_variant.sku", "badge"),
        Column("Product", "name", "link", link="catalog:product_detail") if can_detail else Column("Product", "name"),
        Column("Category", "category.name"),
        Column("Brand", "brand.name"),
        Column("Price", "default_variant.selling_price", "money", "end"),
    ]
    from .workspace_filters import product_filters
    can_cost = _allowed(request.user, workspace, _contract("view_cost"))
    qs, filter_context = product_filters(request, workspace, qs, can_cost)
    if can_cost:
        columns.append(Column("Cost", "default_variant.cost_price", "money", "end"))
    columns += [
        Column("Unit", "base_unit.abbreviation"),
        Column("Status", "is_active", "bool"),
    ]
    actions = [{"label": "View", "url": "catalog:product_detail", "icon": "fa-eye"}] if can_detail else []
    if _button(request, workspace, "catalog:product_edit", "update"):
        actions.append({"label": "Edit", "url": "catalog:product_edit", "icon": "fa-pen"})
    return render_list(
        request, qs, **filter_context,
        title="Products", subtitle="Business catalog • Stock quantities are in Inventory.",
        icon="fa-box-open", search_placeholder="Search name, SKU, barcode or brand",
        create_url=reverse("catalog:product_create") if _button(
            request, workspace, "catalog:product_create", "create",
        ) else None,
        create_label="Add product", columns=columns, actions=actions,
        filters=[choice_filter(
            request, "status", "Active only", [("archived", "Archived"), ("all", "All products")],
        )],
        empty_text="No products match your search.",
    )


def product_detail(request, workspace, pk):
    product = get_object_or_404(_products(workspace), pk=pk)
    from apps.core import catalog_config
    toggle = "deactivate" if product.is_active else "activate"
    return render(request, "catalog/product_detail.html", {
        "product": product,
        "variants": product.variants.prefetch_related("barcodes"),
        "conversions": product.unit_conversions.select_related("from_unit", "to_unit"),
        "can_manage": False, "can_inventory": False,
        "can_cost": _allowed(request.user, workspace, _contract("view_cost")),
        "secure_catalog": True,
        "can_variant_create": (catalog_config.enabled() and product.is_active
            and _synchronized("catalog:variant_create") and _allowed(
                request.user, workspace, _contract("view"), action_for(CATALOG, "variants", "create"))),
        "can_product_edit": _button(request, workspace, "catalog:product_edit", "update"),
        "can_product_toggle": _button(request, workspace, "catalog:product_toggle", toggle),
        "workspace_revision": workspace.revision,
        "catalog_blocker": reason(product),
    })


class SecureProductForm(BootstrapFormMixin, forms.ModelForm):
    subcategory = SubcategoryChoice(
        queryset=Subcategory.objects.select_related("category").filter(is_active=True),
        required=False,
    )
    sku = forms.CharField(max_length=40, required=False, help_text="Blank generates an SKU.")
    selling_price = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0)
    wholesale_price = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    cost_price = forms.DecimalField(max_digits=14, decimal_places=4, min_value=0, required=False)

    class Meta:
        model = Product
        fields = CREATE_FIELDS

    def __init__(self, *args, variant, edit_cost, **kwargs):
        super().__init__(*args, **kwargs)
        self.variant = variant
        self.edit_cost = edit_cost
        if self.instance.pk:
            for field in CREATE_FIELDS:
                if field not in EDIT_FIELDS:
                    self.fields.pop(field, None)
            self.fields.pop("sku")
        if not edit_cost:
            self.fields.pop("cost_price")
        from apps.core import catalog_config
        from .configuration import choices
        if not catalog_config.enabled():
            for name in ("purchase_unit", "selling_unit"):
                self.fields.pop(name, None)
        for name in ("category", "subcategory", "brand", "base_unit", "purchase_unit", "selling_unit"):
            if name in self.fields:
                query = self.fields[name].queryset.filter(is_active=True)
                business = self.instance.business_entity_id
                if catalog_config.enabled():
                    owner = "category__business_entity_id" if name == "subcategory" else "business_entity_id"
                    allowed = Q(**{owner: business})
                    current = getattr(self.instance, name + "_id", None)
                    if current and self.instance.pk:
                        allowed |= Q(pk=current, **{owner + "__isnull": True})
                    query = query.filter(allowed)
                    if name == "subcategory":
                        query = query.filter(category__is_active=True)
                self.fields[name].queryset = choices(query, business)
        if variant:
            self.fields["selling_price"].initial = variant.selling_price
            self.fields["wholesale_price"].initial = variant.wholesale_price
            if edit_cost:
                self.fields["cost_price"].initial = variant.cost_price

    def clean(self):
        data = super().clean()
        from .services import ConversionError, conversion_factor
        base = data.get("base_unit")
        for name in ("purchase_unit", "selling_unit"):
            if base and data.get(name):
                try:
                    conversion_factor(data[name], base)
                except ConversionError:
                    self.add_error(name, "Define a conversion to the base unit first.")
        category, subcategory = data.get("category"), data.get("subcategory")
        if category and category.require_expiry:
            if not self.instance.pk:
                data["track_expiry"] = data["track_batches"] = True
            elif category.pk != self.instance.category_id and not self.instance.track_expiry:
                self.add_error("category", "This category requires expiry tracking. Existing stock cannot be converted here.")
        if category and subcategory and subcategory.category_id != category.pk:
            self.add_error("subcategory", "Choose a subcategory of the selected category.")
        return data

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        if sku and ProductVariant.objects.filter(
            business_key=self.instance.business_entity_id, sku=sku,
        ).exists():
            raise forms.ValidationError("This SKU is already in use in this business.")
        return sku


def _default_variant(product):
    variants = list(product.variants.select_for_update().filter(is_default=True)[:2])
    if len(variants) != 1 or variants[0].business_key != product.business_entity_id:
        raise PermissionDenied("Product has an inconsistent default variant.")
    return variants[0]


def _product_destination(pk):
    if pk and _synchronized("catalog:product_detail"):
        return reverse("catalog:product_detail", args=[pk])
    return reverse(LIST)


def _form(request, workspace, product=None):
    creating = product is None
    if creating:
        product = Product(business_entity_id=workspace.business_id)
        variant = None
    else:
        variant = _default_variant(product)

    edit_cost = _allowed(request.user, workspace, _contract("view_cost"), _contract("update_cost"))
    if request.method == "POST" and "cost_price" in request.POST and not edit_cost:
        raise PermissionDenied("Cost editing is not authorized.")
    fields = CREATE_FIELDS if creating else EDIT_FIELDS
    old = {} if creating else audit.snapshot(product, fields)
    price_fields = ("selling_price", "wholesale_price") + (("cost_price",) if edit_cost else ())
    old_prices = audit.snapshot(variant, price_fields) if variant else {}
    form = SecureProductForm(
        request.POST if request.method == "POST" else None,
        instance=product, variant=variant, edit_cost=edit_cost,
    )
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                saved = form.save(commit=False)
                if creating:
                    saved.save()
                    variant = ProductVariant(
                        product=saved, name="Standard", is_default=True,
                        sku=form.cleaned_data["sku"] or generate_sku(
                            saved.category, business_entity_id=workspace.business_id,
                        ),
                    )
                else:
                    saved.save(update_fields=[*fields, "updated_at"])
                variant.selling_price = form.cleaned_data["selling_price"]
                variant.wholesale_price = form.cleaned_data["wholesale_price"] or 0
                if edit_cost and form.cleaned_data["cost_price"] is not None:
                    variant.cost_price = form.cleaned_data["cost_price"]
                if creating:
                    variant.save()
                else:
                    variant.save(update_fields=[*price_fields, "updated_at"])
                new = audit.snapshot(saved, fields)
                if creating:
                    audit.record(audit.Action.CREATE, "catalog", request=request, instance=saved,
                                 new={**new, "business_entity_id": workspace.business_id,
                                      "sku": variant.sku, **audit.snapshot(variant, price_fields)},
                                 message="Product created in operational workspace")
                else:
                    previous, updated = audit.changed_fields(old, new)
                    if updated:
                        audit.record(audit.Action.UPDATE, "catalog", request=request, instance=saved,
                                     old=previous, new=updated, message="Product updated")
                    previous, updated = audit.changed_fields(old_prices, audit.snapshot(variant, price_fields))
                    if updated:
                        audit.record(audit.Action.PRICE_CHANGE, "catalog", request=request, instance=saved,
                                     old=previous, new=updated, message="Product prices updated")
        except IntegrityError:
            # The database constraint is the final SKU-uniqueness authority.
            form.add_error(None, "Unable to save this product. Check for a duplicate SKU and retry.")
        else:
            messages.success(request, f"Product '{saved.name}' was saved.")
            return redirect(_product_destination(saved.pk))

    return render(request, "catalog/secure_product_form.html", {
        "category_map": {str(pk): str(parent) for pk, parent in
                         form.fields["subcategory"].queryset.values_list("pk", "category_id")},
        "expiry_categories": [str(pk) for pk in form.fields["category"].queryset.filter(
            require_expiry=True).values_list("pk", flat=True)],
        "form": form, "title": "Add product" if creating else f"Edit product: {product.name}",
        "back_url": _product_destination(product.pk),
        "workspace_revision": workspace.revision,
    })


def product_create(request, workspace):
    return _form(request, workspace)


def product_edit(request, workspace, pk):
    product = get_object_or_404(_products(workspace).select_for_update(), pk=pk)
    return _form(request, workspace, product)


def product_toggle(request, workspace, pk):
    product = get_object_or_404(_products(workspace).select_for_update(), pk=pk)
    old = product.is_active
    # Resolve the action from the actual locked record, never the submitted action.
    action = "deactivate" if old else "activate"
    if not _allowed(request.user, workspace, _contract(action)):
        raise PermissionDenied("Product status change is not authorized.")
    if request.POST.getlist("target_status") != ["archive" if old else "restore"]:
        raise PermissionDenied("Product status changed. Reopen its details.")
    variant = _default_variant(product)
    if old and blocked(request, product):
        return redirect(_product_destination(pk))
    product.is_active = not old
    product.save(update_fields=["is_active", "updated_at"])
    variant.is_active = product.is_active
    variant.save(update_fields=["is_active", "updated_at"])
    audit.record(audit.Action.UPDATE, "catalog", request=request, instance=product,
                 old={"is_active": old}, new={"is_active": product.is_active},
                 message="Product archived" if old else "Product restored")
    messages.success(request, "Product archived." if old else "Product restored.")
    return redirect(_product_destination(pk))


class VariantForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProductVariant
        fields = ("name", "sku", "selling_price", "wholesale_price", "cost_price")

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        business = self.instance.product.business_entity_id
        if (len(sku) > 40 or ProductVariant.objects.filter(business_key=business, sku__iexact=sku).exists()
                or ProductBarcode.objects.filter(business_key=business, code__iexact=sku).exists()):
            raise forms.ValidationError("Choose a unique SKU of up to 40 characters.")
        return sku


def variant_create(request, workspace, pk):
    product = get_object_or_404(_products(workspace).select_for_update(), pk=pk, is_active=True)
    form = VariantForm(request.POST if request.method == "POST" else None,
                       instance=ProductVariant(product=product, name=""))
    if not _allowed(request.user, workspace, _contract("view_cost"), _contract("update_cost")):
        form.fields.pop("cost_price")
    if request.method == "POST":
        if set(request.POST) - set(form.fields) - {"workspace_revision", "csrfmiddlewaretoken"}:
            raise PermissionDenied
        if form.is_valid():
            try:
                with transaction.atomic():
                    variant = form.save()
                    audit.record(audit.Action.CREATE, "catalog", request=request, instance=variant,
                                 new=audit.snapshot(variant, list(form.fields)), message="Product variant created")
            except IntegrityError:
                form.add_error(None, "This variant name or SKU is already in use.")
            else:
                messages.success(request, "Variant added.")
                return redirect(_product_destination(product.pk))
    return render(request, "catalog/secure_product_form.html", {
        "form": form, "title": f"Add variant · {product.name}", "back_url": _product_destination(product.pk),
        "workspace_revision": workspace.revision, "variant_form": True,
    })


HANDLERS = {
    "variant_create": variant_create,
    "product_list": product_list,
    "product_detail": product_detail,
    "product_create": product_create,
    "product_edit": product_edit,
    "product_toggle": product_toggle,
}
