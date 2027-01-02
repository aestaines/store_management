"""Scoped product tools. All entry points run inside the catalog authorization transaction."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.tenant_access import tenant_warehouses
from apps.audit_logs import services as audit
from apps.core import catalog_config, store_inventory
from apps.core.action_registry import CATALOG, action_for
from apps.core.exporting import export_response
from apps.core.inventory_overview_pilot import overview_visible
from apps.core.lifecycle import reason
from apps.inventory.models import StockLevel
from . import secure_products as catalog
from .configuration import RuleForm, connected, owned
from .models import UnitConversion, UnitOfMeasurement


def permitted(request, scope, route, *actions):
    return catalog._synchronized("catalog:" + route) and catalog._allowed(
        request.user, scope, catalog._contract("view"), *(catalog._contract(a) for a in actions))


def list_tools(request, scope):
    if not catalog_config.enabled():
        return {}
    tools = {}
    for route, actions in catalog_config.PRODUCT_TOOLS.items():
        if route == "product_conversion_create":
            continue
        for action in actions:
            required = [action]
            if action == "import":
                required.append("create")
            if action.startswith("bulk_"):
                required.append(action.removeprefix("bulk_"))
            tools[action] = permitted(request, scope, route, *required)
    query = request.GET.copy()
    for key in ("format", "selection", "product_ids", "page"):
        query.pop(key, None)
    return dict(catalog_tools=tools, export_query=query.urlencode(), workspace_revision=scope.revision,
                selectable=any(tools[k] for k in ("bulk_activate", "bulk_deactivate", "export", "print")))


def selected(values):
    if not values or len(values) > 100 or any(
            not v.isascii() or not v.isdecimal() or len(v) > 18 or int(v) < 1 for v in values):
        raise PermissionDenied("Select up to 100 products on this page.")
    ids = {int(v) for v in values}
    if len(ids) != len(values):
        raise PermissionDenied
    return ids


def bulk_status(request, scope):
    ids = selected(request.POST.getlist("product_ids"))
    rows = list(catalog._products(scope).filter(pk__in=ids).select_for_update().order_by("pk"))
    if len(rows) != len(ids):
        raise PermissionDenied
    active = request.POST["operation"] == "activate"
    pending = []
    for product in rows:
        if product.is_active == active:
            continue
        from .replacement import status_blocker
        problem = status_blocker(product, active)
        if problem:
            messages.error(request, f"No changes made. {product.name} — {problem}")
            return redirect(catalog.LIST)
        if not active:
            problem = reason(product)
            if problem:
                messages.error(request, f"No changes made. {product.name} — {problem}")
                return redirect(catalog.LIST)
        pending.append((product, catalog._default_variant(product)))
    for product, variant in pending:
        for record in (product, variant):
            record.is_active = active
            record.save(update_fields=["is_active", "updated_at"])
        audit.record(audit.Action.UPDATE, "catalog", request=request, instance=product,
                     old={"is_active": not active}, new={"is_active": active}, message="Bulk product status")
    messages.success(request, f"Updated {len(pending)} products. Unchanged {len(rows) - len(pending)}.")
    return redirect(catalog.LIST)


def download(request, scope, pdf):
    qs, context, cost = catalog.filtered_products(request, scope)
    if context["product_filters"].errors:
        return HttpResponseBadRequest("Correct the product filters before exporting.")
    if request.GET.get("selection") == "selected" or "product_ids" in request.GET:
        ids = selected(request.GET.getlist("product_ids"))
        qs = qs.filter(pk__in=ids)
        if qs.count() != len(ids):
            raise PermissionDenied
    headers = ["SKU", "Product", "Category", "Subcategory", "Brand", "Unit", "Price", "Status"]
    if cost:
        headers.append("Cost")
    rows = []
    for product in qs.select_related("subcategory").iterator(chunk_size=250):
        variant = product.default_variant
        row = [variant.sku if variant else "", product.name, product.category.name,
               product.subcategory.name if product.subcategory else "", product.brand.name if product.brand else "",
               product.base_unit.abbreviation, variant.selling_price if variant else "",
               "Active" if product.is_active else "Archived"]
        if cost:
            row.append(variant.cost_price if variant else "")
        rows.append(row)
    if pdf:
        return pdf_listing(headers, rows)
    fmt = "xlsx" if request.GET.get("format") == "xlsx" else "csv"
    return export_response(fmt, "products", headers, rows, sheet_title="Products")


def pdf_listing(headers, rows):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import simpleSplit

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="products.pdf"'
    page = Canvas(response, pagesize=landscape(A4))
    page.setTitle("Products")
    widths = [90, 164, 100, 95, 91, 47, 63, 61, 65]
    font = "DejaVuSans"

    def heading():
        page.setFont(font, 15)
        page.drawString(30, 554, "Products")
        page.setFont(font, 9)
        page.drawRightString(806, 554, f"{len(rows)} products   /   Page {page.getPageNumber()}")
        page.setFillColorRGB(.1, .19, .35)
        page.rect(26, 518, sum(widths[:len(headers)]), 22, stroke=0, fill=1)
        page.setFillColorRGB(1, 1, 1)
        x = 30
        for label, width in zip(headers, widths):
            page.drawString(x, 525, label)
            x += width
        page.setFillColorRGB(.1, .15, .2)
        page.setFont(font, 8)
        return 504

    y = heading()
    for row in rows:
        cells = [simpleSplit(str(value), font, 8, width - 8) for value, width in zip(row, widths)]
        height = 10 * max(map(len, cells)) + 8
        if y - height < 26:
            page.showPage()
            y = heading()
        x = 30
        for lines, width in zip(cells, widths):
            for i, line in enumerate(lines):
                page.drawString(x, y - 10 * i, line)
            x += width
        y -= height
        page.setStrokeColorRGB(.82, .85, .89)
        page.line(26, y + 11, 26 + sum(widths[:len(headers)]), y + 11)
    page.save()
    return response


def detail_tools(request, scope, product):
    business = scope.business_id
    conversions = product.unit_conversions.filter(
        Q(from_unit__business_entity_id=business) | Q(from_unit__business_entity__isnull=True),
        Q(to_unit__business_entity_id=business) | Q(to_unit__business_entity__isnull=True),
    ).select_related("from_unit", "to_unit")
    context = dict(conversions=conversions, can_inventory=False)
    if not catalog_config.enabled():
        return context
    if overview_visible(request.user, scope):
        locations = tenant_warehouses(request.user, store=scope.branch_id, workspace_business=business).filter(
            store__business_entity_id=business, is_active=True)
        levels = StockLevel.objects.filter(
            Q(batch=None) | Q(batch__variant_id=F("variant_id")), warehouse__in=locations,
            variant__product=product, variant__business_key=business,
        ).select_related("warehouse", "variant", "batch")
        context.update(can_inventory=True, stock_rows=levels,
                       can_movements=store_inventory.visible(request.user, scope, "inventory:movement_list"))
    if product.is_active and catalog._synchronized("catalog:product_conversion_create"):
        for action in ("create", "delete"):
            context["conversion_" + action] = catalog._allowed(
                request.user, scope, catalog._contract("view"), action_for(CATALOG, "product_conversions", action))
        for rule in conversions:
            rule.token = catalog._version(rule, scope)
    return context


def conversion(request, scope, pk):
    if not catalog._synchronized("catalog:product_detail"):
        raise PermissionDenied
    product = get_object_or_404(catalog._products(scope).select_for_update(), pk=pk, is_active=True)
    home = catalog._product_destination(pk, "unit-conversions")
    business = scope.business_id
    rules = product.unit_conversions.select_for_update()
    if request.POST.get("operation") == "delete":
        rule = get_object_or_404(rules, pk=selected(request.POST.getlist("rule")).pop(),
                                 from_unit__business_entity_id=business, to_unit__business_entity_id=business)
        catalog._require_current(request, scope, rule)
        if (product.purchase_unit_id not in (None, product.base_unit_id)
                or product.selling_unit_id not in (None, product.base_unit_id)):
            messages.error(request, "Keep conversion rules while this product uses multiple units.")
        else:
            audit.record(audit.Action.DELETE, "catalog", request=request, instance=rule,
                         old={"product": pk, "conversion": str(rule)})
            rule.delete()
            messages.success(request, "Conversion removed.")
        return redirect(home)
    post = request.method == "POST"
    form = RuleForm(request.POST if post else None, instance=UnitConversion(product=product))
    for key in ("from_unit", "to_unit"):
        form.fields[key].queryset = owned(UnitOfMeasurement, business).filter(is_active=True)
    if post and form.is_valid():
        rule = form.instance
        edges = list(owned(UnitConversion, business).values_list("from_unit_id", "to_unit_id"))
        edges.extend(rules.values_list("from_unit_id", "to_unit_id"))
        group = connected(edges, [rule.from_unit_id])
        if rule.to_unit_id in group:
            form.add_error(None, "These units are already connected.")
        elif product.base_unit_id not in group and product.base_unit_id not in connected(edges, [rule.to_unit_id]):
            form.add_error(None, "Connect this rule to the product’s base unit.")
        else:
            form.save()
            audit.record(audit.Action.CREATE, "catalog", request=request, instance=rule,
                         new={"product": pk, "conversion": str(rule)})
            messages.success(request, "Product conversion added.")
            return redirect(home)
    return render(request, "catalog/secure_product_form.html", {
        "form": form, "title": f"Add conversion · {product.name}", "back_url": home,
        "workspace_revision": scope.revision, "conversion_form": True,
    })


def dispatch(name, request, scope, pk):
    if name == "product_bulk_status":
        return bulk_status(request, scope)
    if name == "product_conversion_create":
        return conversion(request, scope, pk)
    if name in ("product_export", "product_export_pdf"):
        return download(request, scope, name == "product_export_pdf")
    from .workspace_import import import_page, template
    return template(request) if name == "product_import_template" else import_page(request, scope)
