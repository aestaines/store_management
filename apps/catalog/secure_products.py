"""Opt-in live catalog. No legacy permission or tenant fallback."""
from functools import wraps

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import add_never_cache_headers

from apps.audit_logs import services as audit
from apps.core.action_registry import CATALOG, action_for
from apps.core.authorization_scope import valid_scope_id
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.crud import render_list
from apps.core.forms import BootstrapFormMixin
from apps.core.lifecycle import annotate_usage, blocked, reason
from apps.core.models import PageRoute
from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.tables import Column, choice_filter
from apps.stores.business_workspace_session import current_workspace

from .forms import SubcategoryChoice
from .business_scope import business_products
from .scales import ScaleFormMixin
from .models import Product, ProductVariant, ProductBarcode, Subcategory, Category, Brand
from . import ean, fulfillment, replacement
from .services import generate_sku, generate_internal_barcode

PAGE = "catalog.products"
LIST = "catalog:product_list"
REVIEWED = {
    LIST: ("GET", "HEAD"),
    "catalog:product_detail": ("GET", "HEAD"),
    "catalog:product_create": ("GET", "HEAD", "POST"),
    "catalog:product_edit": ("GET", "HEAD", "POST"),
    "catalog:product_toggle": ("POST",),
    "catalog:variant_create": ("GET", "HEAD", "POST"),
    "catalog:variant_edit": ("GET", "HEAD", "POST"),
    "catalog:variant_toggle": ("POST",),
    "catalog:barcode_create": ("GET", "HEAD", "POST"),
    "catalog:barcode_delete": ("POST",),
    "catalog:weighing": ("GET", "HEAD", "POST"),
    "catalog:variant_label": ("GET", "HEAD"),
    "catalog:product_import": ("GET", "HEAD", "POST"),
    "catalog:product_import_template": ("GET", "HEAD"),
    "catalog:product_export": ("GET", "HEAD"),
    "catalog:product_export_pdf": ("GET", "HEAD"),
    "catalog:product_bulk_status": ("POST",),
    "catalog:product_conversion_create": ("GET", "HEAD", "POST"),
}

# Product-level fields, not ownership or lifecycle. On edit, preserve existing
# tracking, tax and identifiers. Unit corrections require separate checks below.
EDIT_FIELDS = ("name", "description", "category", "subcategory", "brand", "image", "featured")
CREATE_FIELDS = EDIT_FIELDS + (
    "base_unit", "purchase_unit", "selling_unit", "tax_type", "is_sc_pwd_20_eligible", "is_bnpc_5_eligible",
    "min_stock_level", "reorder_level", "track_batches", "track_expiry", "made_to_order",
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
        if name == "weighing" and not catalog_config.enabled():
            raise PermissionDenied
        if catalog_config.enabled() and route in catalog_config.ROUTES:
            return catalog_config.dispatch(request, route, args, kwargs)
        if (name in catalog_config.VARIANT_ROUTES or name in catalog_config.PRODUCT_TOOLS) and not catalog_config.enabled():
            raise PermissionDenied
        match = getattr(request, "resolver_match", None)
        if (
            route not in REVIEWED or request.method not in REVIEWED[route]
            or match is None or match.view_name != route or args
        ):
            raise PermissionDenied("Unreviewed catalog operation.")
        pk = kwargs.get("pk")
        expected_pk = name in {"product_detail", "product_edit", "product_toggle", "product_conversion_create"} or name in catalog_config.VARIANT_ROUTES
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
        if name in catalog_config.VARIANT_ROUTES and request.method == "POST":
            if any(len(request.POST.getlist(k)) != 1 for k in request.POST):
                raise PermissionDenied
        if name in catalog_config.PRODUCT_TOOLS and request.method == "POST":
            if any(len(request.POST.getlist(k)) != 1 for k in request.POST if k != "product_ids"):
                raise PermissionDenied
        if name == "product_bulk_status":
            operation = request.POST.get("operation")
            if operation not in ("activate", "deactivate"):
                raise PermissionDenied
            contracts.extend([_contract(operation), _contract("bulk_" + operation)])
        elif name == "product_conversion_create":
            operation = request.POST.get("operation", "create")
            if operation not in ("create", "delete"):
                raise PermissionDenied
            contracts.append(action_for(CATALOG, "product_conversions", operation))
        elif route == "catalog:variant_toggle":
            target = request.POST.get("target_status")
            if target not in ("activate", "deactivate"):
                raise PermissionDenied
            contracts.append(action_for(CATALOG, "variants", target))
        elif route != "catalog:product_toggle":
            contract = action_for_route(route, request.method)
            if contract is None:
                raise PermissionDenied("Unregistered catalog action.")
            if contract not in contracts:
                contracts.append(contract)

        if name == "product_edit" and (request.GET.get("replace") == "1"
                or request.POST.get("operation") in ("replacement_prepare", "replacement_complete")):
            for action in ("update", "create", "activate", "deactivate"):
                if _contract(action) not in contracts:
                    contracts.append(_contract(action))
        if name == "product_import":
            contracts.append(_contract("create"))
        with authorized_runtime_transaction(
            actor=request.user, business_id=workspace.business_id,
            branch_id=workspace.branch_id, page_key=PAGE, contracts=tuple(contracts),
        ):
            if not _synchronized(route) or (route != LIST and not _synchronized(LIST)):
                raise PermissionDenied("Catalog route unavailable.")
            validated = require_operational_workspace(request, revision=workspace.revision)
            if validated != workspace:
                raise PermissionDenied("Operational workspace changed.")
            if name in catalog_config.VARIANT_ROUTES and not _synchronized("catalog:product_detail"):
                raise PermissionDenied
            if name in catalog_config.PRODUCT_TOOLS:
                from .workspace_tools import dispatch
                response = dispatch(name, request, validated, pk)
            else:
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
    return business_products(workspace.business_id)


def filtered_products(request, workspace):
    qs = _products(workspace).select_related("category", "brand", "base_unit")
    qs = qs.prefetch_related(Prefetch(
        "variants", queryset=ProductVariant.objects.filter(is_default=True, business_key=workspace.business_id),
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
    from .workspace_filters import product_filters
    can_cost = _allowed(request.user, workspace, _contract("view_cost"))
    qs, ctx = product_filters(request, workspace, qs, can_cost)
    return qs, ctx, can_cost


def product_edit_visible(request, workspace):
    return _button(request, workspace, "catalog:product_edit", "update")


def station_visible(user, workspace):
    from apps.core import catalog_config
    return (catalog_config.enabled() and _synchronized(LIST) and _synchronized("catalog:weighing")
            and _allowed(user, workspace, _contract("view"), action_for(CATALOG, "weighing", "print")))


def product_list(request, workspace):
    from .workspace_tools import list_tools
    qs, filter_context, can_cost = filtered_products(request, workspace)
    filter_context.update(list_tools(request, workspace))
    filter_context["weighing"] = station_visible(request.user, workspace)
    can_detail = _synchronized("catalog:product_detail")
    columns = [
        Column("SKU", "default_variant.sku", "badge"),
        Column("Product", "name", "link", link="catalog:product_detail") if can_detail else Column("Product", "name"),
        Column("Category", "category.name", "product_category"),
        Column("Brand", "brand.name"),
        Column("Price", "default_variant.selling_price", "money", "end"),
    ]
    if can_cost:
        columns.append(Column("Cost", "default_variant.cost_price", "money", "end"))
    columns += [
        Column("Unit", "base_unit.abbreviation"),
        Column("Status", "is_active", "bool"),
    ]
    actions = [{"label": "View", "url": "catalog:product_detail", "icon": "fa-eye"}] if can_detail else []
    if product_edit_visible(request, workspace):
        actions.append({"label": "Edit", "url": "catalog:product_edit", "icon": "fa-pen"})
    return render_list(
        request, qs, **filter_context,
        product_badges=True, title="Products", subtitle="Business catalog • Stock quantities are in Inventory.",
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
    if request.GET.get("video") == "1":
        from .marketing_video import serve
        return serve(request, product.marketing_video_key)
    from apps.core import catalog_config
    rights = {}
    if catalog_config.enabled() and product.is_active:
        for key, (route, resource, action) in catalog_config.VARIANT_ACTIONS.items():
            rights[key] = _synchronized("catalog:" + route) and _allowed(
                request.user, workspace, _contract("view"), action_for(CATALOG, resource, action))
    variants = annotate_usage(product.variants.filter(business_key=workspace.business_id)).prefetch_related(
        Prefetch("barcodes", queryset=ProductBarcode.objects.filter(business_key=workspace.business_id)))
    for variant in variants:
        variant.token = _version(variant, workspace)
        variant.can_toggle = not variant.is_default and rights.get("deactivate" if variant.is_active else "activate")
        for code in variant.barcodes.all():
            code.token = _version(code, workspace)
    can_edit = product_edit_visible(request, workspace)
    from .workspace_tools import detail_tools
    from . import recipes
    can_cost = _allowed(request.user, workspace, _contract("view_cost"))
    toggle = "deactivate" if product.is_active else "activate"
    from apps.customers.discovery_views import product_publication
    publication = product_publication(request, workspace, product, variants)
    successor = replacement.successor(product)
    replacement_source = product if replacement.source_valid(product) else (
        Product.objects.filter(pk=product.replaces_id, business_entity_id=workspace.business_id).first()
        if product.replaces_id and not product.replacement_completed_at else None)
    replacement_visible = bool(replacement_source and replacement.source_valid(replacement_source)
                               and replacement.allowed(request.user, workspace))
    return render(request, "catalog/product_detail.html", {
        "product": product,
        "variants": variants, "variant_rights": rights,
        **detail_tools(request, workspace, product),
        "can_manage": False,
        "can_cost": can_cost,
        "recipe_editor": recipes.editor(product, can_cost) if can_edit and product.made_to_order and product.is_active else None,
        "secure_catalog": True,
        "can_variant_create": rights.get("create"),
        "can_bulk_variants": rights.get("create") and not product.made_to_order
            and not product.unit_for_sale.allow_decimal and not any(v.measure_mode for v in variants),
        "publication": publication,
        "can_product_edit": can_edit,
        "mode_blocker": ("Use the controlled replacement workflow." if replacement.linked(product)
                         else fulfillment.blocker(product)) if can_edit else "",
        "pos_version": _version(product, workspace),
        "can_product_toggle": _button(request, workspace, "catalog:product_toggle", toggle),
        "workspace_revision": workspace.revision,
        "catalog_blocker": replacement.status_blocker(product, not product.is_active) or reason(product),
        "replacement_successor": successor,
        "replacement_source": replacement_source,
        "replacement_visible": replacement_visible,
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
            self.unit_lock = fulfillment.blocker(self.instance) if edit_cost else "Cost editing permission is required."
            self.stock_unit = self.instance.base_unit
            for field in CREATE_FIELDS:
                if field == "base_unit" and not self.unit_lock:
                    self.fields[field].required = False
                    self.fields[field].help_text = "Correct an unused product only. For recipe portions use a unit conversion."
                    self.fields["confirm_unit"] = forms.BooleanField(
                        required=False, label="Confirm base unit correction",
                        help_text="All variants will use the new unit. Review costs and reorder quantities. "
                                  "Numeric values are not converted automatically.")
                    continue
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

    def clean_image(self):
        from django.core.files.uploadedfile import UploadedFile
        from django.core.files.base import ContentFile
        from io import BytesIO
        from PIL import Image, ImageOps
        from uuid import uuid4

        upload = self.cleaned_data.get("image")
        if not isinstance(upload, UploadedFile):
            return upload
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Choose an image up to 5 MB.")
        try:
            upload.seek(0)
            with Image.open(upload) as photo:
                if photo.format not in {"JPEG", "PNG", "WEBP"} or photo.width * photo.height > 25000000:
                    raise forms.ValidationError("Use a JPEG, PNG or WebP photo up to 25 megapixels.")
                photo.thumbnail((960, 960))
                buffer = BytesIO()
                ImageOps.exif_transpose(photo).save(buffer, format="WEBP", quality=85)
                return ContentFile(buffer.getvalue(), name=f"{uuid4().hex}.webp")
        except (OSError, ValueError, Image.DecompressionBombError):
            raise forms.ValidationError("Choose a readable JPEG, PNG or WebP image.")

    def clean(self):
        data = super().clean()
        from .services import ConversionError, conversion_factor
        base = data.get("base_unit")
        if self.instance.pk:
            if self.unit_lock:
                if self.data.get("base_unit") not in (None, "", str(self.instance.base_unit_id)):
                    self.add_error(None, self.unit_lock)
                return self._clean_category(data)
            if not base:
                data["base_unit"] = self.instance.base_unit
            elif base.pk != self.instance.base_unit_id:
                if not data.get("confirm_unit"):
                    self.add_error("confirm_unit", "Confirm the new unit and verify your per-unit cost.")
                if data.get("cost_price") is None:
                    self.add_error("cost_price", "Enter the default variant cost for the new unit.")
                for unit in (self.instance.purchase_unit, self.instance.selling_unit):
                    if unit:
                        try:
                            conversion_factor(unit, base, self.instance)
                        except ConversionError:
                            self.add_error("base_unit", f"Add a conversion from {unit} to {base} first.")
            return self._clean_category(data)
        for name in ("purchase_unit", "selling_unit"):
            if base and data.get(name):
                try:
                    conversion_factor(data[name], base)
                except ConversionError:
                    self.add_error(name, "Define a conversion to the base unit first.")
        return self._clean_category(data)

    def _clean_category(self, data):
        category, subcategory = data.get("category"), data.get("subcategory")
        if data.get("made_to_order"):
            data["track_expiry"] = data["track_batches"] = False
        elif category and category.require_expiry and "track_expiry" in self.fields:
            data["track_expiry"] = data["track_batches"] = True
        if category and subcategory and subcategory.category_id != category.pk:
            self.add_error("subcategory", "Choose a subcategory of the selected category.")
        return data

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        if sku and ProductBarcode.objects.filter(business_key=self.instance.business_entity_id,
                                                  code__iexact=sku).exists():
            raise forms.ValidationError("This SKU is already a barcode in this business.")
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


def _product_destination(pk, section=None):
    if pk and _synchronized("catalog:product_detail"):
        return reverse("catalog:product_detail", args=[pk]) + ("#" + section if section else "")
    return reverse(LIST)


def _form(request, workspace, product=None):
    creating = product is None
    if creating:
        product = Product(business_entity_id=workspace.business_id)
        variant = None
    else:
        variant = _default_variant(product)
        if request.method == "POST" and request.POST.get("base_unit") not in (None, "", str(product.base_unit_id)):
            # Inventory postings lock variants. Check balances only after acquiring the same locks.
            list(product.variants.select_for_update().order_by("pk").values_list("pk", flat=True))

    edit_cost = _allowed(request.user, workspace, _contract("view_cost"), _contract("update_cost"))
    if request.method == "POST" and "cost_price" in request.POST and not edit_cost:
        raise PermissionDenied("Cost editing is not authorized.")
    fields = CREATE_FIELDS if creating else (*EDIT_FIELDS, "base_unit")
    old = {} if creating else {**audit.snapshot(product, fields), "image": str(product.image)}
    price_fields = ("selling_price", "wholesale_price") + (("cost_price",) if edit_cost else ())
    old_prices = audit.snapshot(variant, price_fields) if variant else {}
    form = SecureProductForm(
        request.POST if request.method == "POST" else None,
        files=request.FILES or None, instance=product, variant=variant, edit_cost=edit_cost,
    )
    if request.method == "POST" and form.is_valid():
        if not creating and product.base_unit_id != form.stock_unit.pk:
            if not request.POST.get("version"):
                raise PermissionDenied("Reopen this product to correct the unit.")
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
                new = {**audit.snapshot(saved, fields), "image": str(saved.image)}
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

    from apps.customers import discovery_policy
    return render(request, "catalog/secure_product_form.html", {
        "category_map": {str(pk): str(parent) for pk, parent in
                         form.fields["subcategory"].queryset.values_list("pk", "category_id")},
        "expiry_categories": [str(pk) for pk in form.fields["category"].queryset.filter(
            require_expiry=True).values_list("pk", flat=True)],
        "version": _version(product, workspace) if not creating else "",
        "form": form, "title": "Add product" if creating else f"Edit product: {product.name}",
        "publication_link": (_product_destination(product.pk, "storefront-publication"))
            if not creating and _synchronized("catalog:product_detail")
            and discovery_policy.owner_allowed(request.user, workspace)
            else "",
        "back_url": _product_destination(product.pk),
        "workspace_revision": workspace.revision,
    })


def product_create(request, workspace):
    return _form(request, workspace)


def product_edit(request, workspace, pk):
    product = get_object_or_404(_products(workspace).select_for_update(), pk=pk)
    if request.GET.get("replace") == "1" or request.POST.get("operation") in ("replacement_prepare", "replacement_complete"):
        return replacement.view(request, workspace, product)
    if request.method == "POST" and "operation" in request.POST:
        if request.POST.get("operation") == "recipe":
            return _save_recipe(request, workspace, product)
        if request.POST.get("operation") == "marketing_video":
            return _save_marketing_video(request, workspace, product)
        return _save_pos_settings(request, workspace, product)
    if request.method == "POST" and "version" in request.POST:
        _require_current(request, workspace, product)
    return _form(request, workspace, product)


def _save_marketing_video(request, workspace, product):
    from django.core.exceptions import ValidationError
    from . import marketing_video

    post = request.POST
    allowed = {"csrfmiddlewaretoken", "operation", "version", "workspace_revision", "remove"}
    if (set(post) - allowed or any(len(values) != 1 for _, values in post.lists())
            or set(request.FILES) - {"video"} or len(request.FILES.getlist("video")) > 1
            or post.get("remove", "yes") != "yes" or not product.is_active):
        raise PermissionDenied("Invalid product video operation.")
    destination = _product_destination(product.pk, "marketing-video")
    _require_current(request, workspace, product)
    remove = "remove" in post
    upload = request.FILES.get("video")
    if remove == (upload is not None):
        messages.error(request, "Choose one MP4 video to upload or remove the current video.")
        return redirect(destination)
    previous = product.marketing_video_key
    new_key = ""
    try:
        if upload is not None:
            new_key = marketing_video.save_upload(upload)
        with transaction.atomic():
            product.marketing_video_key = new_key
            product.save(update_fields=["marketing_video_key", "updated_at"])
            audit.record(audit.Action.UPDATE, "catalog", request=request, instance=product,
                         old={"marketing_video": bool(previous)}, new={"marketing_video": bool(new_key)},
                         message="Removed product marketing video" if remove else (
                             "Replaced product marketing video" if previous else "Uploaded product marketing video"))
            marketing_video.remove_after_commit(previous, using=product._state.db)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect(destination)
    except Exception:
        marketing_video.discard(new_key)
        raise
    messages.success(request, "Product video removed." if remove else "Product video saved.")
    return redirect(destination)


def _save_recipe(request, workspace, product):
    from . import recipes
    post = request.POST
    fields = ("variant_id", "quantity", "group", "choice", "measure_unit_id", "measure_amount")
    allowed = {"csrfmiddlewaretoken", "operation", "version", "workspace_revision",
               "ingredient", "amount", "measure", "condition", "clear_recipe"}
    if not product.is_active or not product.made_to_order or set(post) - allowed or post.getlist("operation") != ["recipe"]:
        raise PermissionDenied
    destination = _product_destination(product.pk, "recipe")
    if post.getlist("version") != [_version(product, workspace)]:
        messages.warning(request, "Product changed. Review the latest recipe before saving.")
        return redirect(destination)
    if fulfillment.on_hold(product):
        messages.warning(request, "Complete or discard held sales of this product before changing its recipe.")
        return redirect(destination)
    before = list(product.recipe.values(*fields))
    try:
        recipes.replace(product, post)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(destination)
    audit.record(audit.Action.UPDATE, "catalog", request=request, instance=product,
                 old={"recipe": before}, new={"recipe": list(product.recipe.values(*fields))},
                 message="Updated product recipe")
    messages.success(request, "Recipe saved.")
    return redirect(destination)


def _save_pos_settings(request, workspace, product):
    from .menu import ROW_FIELDS, read_groups
    fields = ("featured", "made_to_order")
    allowed = {"csrfmiddlewaretoken", "operation", "version", "workspace_revision", "menu_editor", *fields, *ROW_FIELDS}
    if (request.POST.get("operation") != "pos_settings" or set(request.POST) - allowed
            or any(len(values) != 1 for name, values in request.POST.lists() if name not in ROW_FIELDS)
            or any(request.POST.get(k, "on") != "on" for k in fields)):
        raise PermissionDenied
    destination = _product_destination(product.pk, "pos-settings")
    if request.POST.get("version") != _version(product, workspace):
        messages.warning(request, "This product changed. Review its current settings before saving again.")
        return redirect(destination)
    if not product.is_active:
        raise PermissionDenied("Inactive product fulfillment settings are locked.")
    before = audit.snapshot(product, fields)
    desired = {key: key in request.POST for key in fields}
    before["menu_groups"] = product.menu_groups
    try:
        groups = read_groups(request.POST) if "menu_editor" in request.POST else product.menu_groups
        if groups and not desired["made_to_order"]:
            raise ValueError("Enable made to order or remove all menu choices.")
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(destination)
    from .recipes import choices
    if set(product.recipe.exclude(group="").values_list("group", "choice")) - set(choices(groups)):
        messages.error(request, "Remove linked recipe rows before renaming or removing a choice.")
        return redirect(destination)
    desired["menu_groups"] = groups
    if desired == before:
        messages.info(request, "POS settings are already up to date.")
        return redirect(destination)
    updated = ["featured", "updated_at"]
    if desired["made_to_order"] != product.made_to_order:
        # product_edit locks the product inside the authorized transaction.
        reason = ("Use the controlled replacement workflow." if replacement.linked(product)
                  else fulfillment.blocker(product))
        if reason:
            messages.error(request, "Settings unchanged. " + reason)
            return redirect(destination)
        updated.extend(["made_to_order", "track_expiry", "track_batches"])
        product.made_to_order = desired["made_to_order"]
    product.menu_groups = groups
    updated.append("menu_groups")
    product.featured = desired["featured"]
    product.save(update_fields=updated)
    audit.record(audit.Action.UPDATE, "catalog", request=request, instance=product,
                 old=before, new=desired, message="Updated product POS settings")
    messages.success(request, "POS settings saved.")
    return redirect(destination)


def product_toggle(request, workspace, pk):
    product = get_object_or_404(_products(workspace).select_for_update(), pk=pk)
    old = product.is_active
    # Resolve the action from the actual locked record, never the submitted action.
    action = "deactivate" if old else "activate"
    if not _allowed(request.user, workspace, _contract(action)):
        raise PermissionDenied("Product status change is not authorized.")
    if request.POST.getlist("target_status") != ["archive" if old else "restore"]:
        raise PermissionDenied("Product status changed. Reopen its details.")
    problem = replacement.status_blocker(product, not old)
    if problem:
        messages.error(request, problem)
        return redirect(_product_destination(pk))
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


class VariantForm(ScaleFormMixin, BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProductVariant
        fields = ("name", "size", "color", "sku", "measure_mode", "pack_mode", "order_minutes", "pack_pricing", "prevent_repack",
                  "scale_prefix", "scale_plu", "scale_value", "selling_price", "wholesale_price", "cost_price", "image")

    clean_image = SecureProductForm.clean_image

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip().upper()
        business = self.instance.product.business_entity_id
        if (len(sku) > 40 or ProductVariant.objects.filter(business_key=business, sku__iexact=sku).exclude(pk=self.instance.pk).exists()
                or ProductBarcode.objects.filter(business_key=business, code__iexact=sku).exists()):
            raise forms.ValidationError("Choose a unique SKU of up to 40 characters.")
        return sku


def _version(obj, workspace):
    return signing.Signer(salt="catalog.variant.v1").sign_object([
        workspace.business_id, workspace.revision, obj._meta.label, obj.pk, obj.updated_at.isoformat(),
    ])


def _require_current(request, workspace, obj):
    if request.method == "POST" and request.POST.get("version") != _version(obj, workspace):
        raise PermissionDenied("This record changed. Reopen the product.")


def _variants(workspace):
    return ProductVariant.objects.select_related("product").filter(
        business_key=workspace.business_id, product__in=_products(workspace).filter(is_active=True))


def variant_create(request, workspace, pk):
    product = get_object_or_404(_products(workspace).select_for_update(), pk=pk, is_active=True)
    if "bulk" in request.GET:
        if request.GET.getlist("bulk") != ["1"] or set(request.GET) != {"bulk"}:
            raise PermissionDenied
        from .bulk_variants import editor
        return editor(request, workspace, product,
                      can_cost=_allowed(request.user, workspace, _contract("view_cost"), _contract("update_cost")))
    return _variant_form(request, workspace, ProductVariant(product=product, name=""))


def variant_edit(request, workspace, pk):
    variant = get_object_or_404(_variants(workspace).select_for_update(), pk=pk)
    if variant.is_default and not product_edit_visible(request, workspace):
        raise PermissionDenied
    _require_current(request, workspace, variant)
    return _variant_form(request, workspace, variant)


def _variant_form(request, workspace, variant):
    editing = bool(variant.pk)
    product = variant.product
    form = VariantForm(request.POST if request.method == "POST" else None, files=request.FILES or None, instance=variant)
    if not _allowed(request.user, workspace, _contract("view_cost"), _contract("update_cost")):
        form.fields.pop("cost_price")
    if request.method == "POST":
        if (set(request.POST) - set(form.fields) - {"workspace_revision", "version", "csrfmiddlewaretoken", "image-clear"}
                or set(request.FILES) - {"image"} or len(request.FILES.getlist("image")) > 1):
            raise PermissionDenied
        fields = [key for key in form.fields if key != "image"]
        old = {**audit.snapshot(variant, fields), "image": str(variant.image)} if editing else {}
        if form.is_valid():
            try:
                with transaction.atomic():
                    variant = form.save()
                    audit.record(audit.Action.UPDATE if editing else audit.Action.CREATE, "catalog",
                                 request=request, instance=variant, old=old,
                                 new={**audit.snapshot(variant, fields), "image": str(variant.image)}, message="Product variant saved")
            except IntegrityError:
                form.add_error(None, "This variant name or SKU is already in use.")
            else:
                messages.success(request, "Variant updated." if editing else "Variant added.")
                return redirect(_product_destination(product.pk, "variants"))
    return render(request, "catalog/secure_product_form.html", {
        "form": form, "title": f"{'Edit' if editing else 'Add'} variant · {product.name}",
        "back_url": _product_destination(product.pk, "variants"), "version": _version(variant, workspace) if editing else "",
        "workspace_revision": workspace.revision, "variant_form": True,
    })


def variant_toggle(request, workspace, pk):
    variant = get_object_or_404(_variants(workspace).select_for_update(), pk=pk)
    _require_current(request, workspace, variant)
    action = "deactivate" if variant.is_active else "activate"
    if variant.is_default or request.POST.get("target_status") != action:
        raise PermissionDenied
    if variant.is_active and blocked(request, variant):
        return redirect(_product_destination(variant.product_id, "variants"))
    variant.is_active = not variant.is_active
    variant.save(update_fields=["is_active", "updated_at"])
    audit.record(audit.Action.UPDATE, "catalog", request=request, instance=variant,
                 old={"is_active": not variant.is_active}, new={"is_active": variant.is_active})
    messages.success(request, "Variant activated." if variant.is_active else "Variant deactivated.")
    return redirect(_product_destination(variant.product_id, "variants"))


class WorkspaceBarcodeForm(BootstrapFormMixin, forms.Form):
    code = forms.CharField(required=False, max_length=64, label="Scan or enter a barcode")
    generate = forms.BooleanField(required=False, label="Generate an internal EAN-13")

    def clean(self):
        data = super().clean()
        if bool(data.get("code")) == bool(data.get("generate")):
            raise forms.ValidationError("Enter a code or choose automatic generation, one at a time.")
        return data


def barcode_create(request, workspace, pk):
    variant = get_object_or_404(_variants(workspace).select_for_update(), pk=pk, is_active=True)
    _require_current(request, workspace, variant)
    form = WorkspaceBarcodeForm(request.POST if request.method == "POST" else None)
    business = workspace.business_id
    if request.method == "POST":
        if set(request.POST) - set(form.fields) - {"workspace_revision", "version", "csrfmiddlewaretoken"}:
            raise PermissionDenied
        if form.is_valid():
            code = form.cleaned_data["code"] or generate_internal_barcode(business_entity_id=business)
            if (ProductVariant.objects.filter(business_key=business, sku__iexact=code).exists()
                    or ProductBarcode.objects.filter(business_key=business, code__iexact=code).exists()):
                form.add_error("code", "This code is already a barcode or SKU in this business.")
            else:
                try:
                    with transaction.atomic():
                        barcode = ProductBarcode.objects.create(
                            variant=variant, code=code, is_primary=not variant.barcodes.exists())
                        audit.record(audit.Action.CREATE, "catalog", request=request, instance=barcode,
                                     new={"variant": variant.pk, "code": code}, message="Barcode added")
                except IntegrityError:
                    form.add_error("code", "This barcode is already in use.")
                else:
                    messages.success(request, f"Barcode {code} added.")
                    return redirect(_product_destination(variant.product_id, "variants"))
    return render(request, "catalog/secure_product_form.html", {
        "form": form, "title": f"Add barcode · {variant.display_name}", "variant_form": True,
        "barcode_form": True, "version": _version(variant, workspace),
        "workspace_revision": workspace.revision, "back_url": _product_destination(variant.product_id, "variants"),
    })


def barcode_delete(request, workspace, pk):
    barcode = get_object_or_404(ProductBarcode.objects.select_for_update().select_related("variant"),
                                pk=pk, business_key=workspace.business_id, variant__in=_variants(workspace))
    _require_current(request, workspace, barcode)
    variant = barcode.variant
    audit.record(audit.Action.DELETE, "catalog", request=request, instance=barcode,
                 old={"code": barcode.code, "variant": variant.pk}, message="Barcode removed")
    barcode.delete()
    if barcode.is_primary:
        replacement = variant.barcodes.filter(business_key=workspace.business_id).order_by("pk").first()
        if replacement:
            replacement.is_primary = True
            replacement.save(update_fields=["is_primary", "updated_at"])
    messages.success(request, "Barcode removed.")
    return redirect(_product_destination(variant.product_id, "variants"))


def variant_label(request, workspace, pk):
    variant = get_object_or_404(_variants(workspace), pk=pk, is_active=True)
    if variant.scale_plu:
        from .scales import label
        return label(request, variant, _product_destination(variant.product_id, "variants"))
    code = variant.barcodes.filter(business_key=workspace.business_id).order_by("-is_primary", "pk").first()
    value = code.code if code else ""
    try:
        copies = max(1, min(60, int(request.GET.get("copies", 12))))
    except ValueError:
        copies = 12
    return render(request, "catalog/label.html", {
        "variant": variant, "code": value, "copies": range(copies), "copy_count": copies,
        "barcode_svg": ean.svg(value) if value.isascii() and ean.is_valid_ean13(value) else "",
        "back_url": _product_destination(variant.product_id, "variants"),
    })


def weighing(request, workspace):
    from apps.sales.weighing import station
    return station(request, workspace)


HANDLERS = {
    "weighing": weighing,
    "variant_create": variant_create,
    "variant_edit": variant_edit,
    "variant_toggle": variant_toggle,
    "barcode_create": barcode_create,
    "barcode_delete": barcode_delete,
    "variant_label": variant_label,
    "product_list": product_list,
    "product_detail": product_detail,
    "product_create": product_create,
    "product_edit": product_edit,
    "product_toggle": product_toggle,
}
