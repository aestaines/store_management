"""Create-only, two-step catalog import. No shared setup, inventory or pricing updates."""
import csv
import io
from zipfile import ZipFile

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render

from apps.audit_logs import services as audit
from apps.core.action_registry import CATALOG, action_for
from apps.core.exporting import export_response
from . import secure_products as catalog
from .configuration import owned, connected
from .forms import ImportForm
from .importer import COLUMNS
from .models import Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion, UnitOfMeasurement

SALT = "catalog.workspace-import.v1"
LIMIT = 1000
REQUIRED = {"sku", "name", "category", "base_unit", "selling_price"}


def template(request):
    fmt = "xlsx" if request.GET.get("format") == "xlsx" else "csv"
    return export_response(fmt, "product_import_template", COLUMNS, [], sheet_title="Products")


def spreadsheet(upload):
    from openpyxl import load_workbook
    with ZipFile(upload) as archive:
        if len(archive.filelist) > 100 or sum(i.file_size for i in archive.filelist) > 12_000_000:
            raise ValueError("Workbook exceeds the import limit.")
    upload.seek(0)
    book = load_workbook(upload, read_only=True, data_only=False, keep_links=False)
    try:
        if len(book.worksheets) != 1:
            raise ValueError("Use one worksheet.")
        sheet = book.worksheets[0]
        if (sheet.max_column or 0) > len(COLUMNS) or (sheet.max_row or 0) > LIMIT + 1:
            raise ValueError("Workbook exceeds the import limit.")
        sheet.reset_dimensions()
        for row in sheet.iter_rows():
            if any(cell.data_type in ("f", "e") for cell in row):
                raise ValueError("Replace formulas or errors with values.")
            yield ["" if cell.value is None else str(cell.value) for cell in row]
    finally:
        book.close()


def read(upload):
    if upload.size > 5_000_000:
        raise ValueError("Maximum upload size is 5 MB.")
    source = spreadsheet(upload) if upload.name.lower().endswith(".xlsx") else csv.reader(
        io.StringIO(upload.read().decode("utf-8-sig")), strict=True)
    header = [s.strip().lower() for s in next(source, [])]
    if len(set(header)) != len(header) or set(header) - set(COLUMNS) or not REQUIRED.issubset(header):
        raise ValueError("Use the template headers without duplicate or unknown columns.")
    rows = []
    for line, cells in enumerate(source, 2):
        if line > LIMIT + 1:
            raise ValueError("Use at most 1,000 rows per import.")
        if not any(value.strip() for value in cells):
            continue
        if len(cells) > len(header) or any(len(value) > 2000 for value in cells):
            raise ValueError(f"Row {line} exceeds the column or cell size limit.")
        rows.append((line, dict(zip(header, [value.strip() for value in cells]))))
    if not rows:
        raise ValueError("No product rows found.")
    return rows


def validate(request, scope, rows):
    business = scope.business_id
    cost = catalog._allowed(request.user, scope, catalog._contract("view_cost"), catalog._contract("update_cost"))
    barcodes = catalog._synchronized("catalog:barcode_create") and catalog._allowed(
        request.user, scope, action_for(CATALOG, "barcodes", "create"))
    categories = {c.name.casefold(): c for c in owned(Category, business).filter(is_active=True)}
    children = {(s.category_id, s.name.casefold()): s for s in owned(Subcategory, business).filter(is_active=True)}
    brands = {b.name.casefold(): b for b in owned(Brand, business).filter(is_active=True)}
    units = {u.abbreviation.casefold(): u for u in owned(UnitOfMeasurement, business).filter(is_active=True)}
    edges = list(owned(UnitConversion, business).values_list("from_unit_id", "to_unit_id"))
    ids = [r.get(k) for _, r in rows for k in ("sku", "barcode") if r.get(k)]
    used = {v.casefold() for v in ProductVariant.objects.filter(
        business_key=business, sku__in=ids).values_list("sku", flat=True)}
    used.update(v.casefold() for v in ProductBarcode.objects.filter(
        business_key=business, code__in=ids).values_list("code", flat=True))
    errors, result, refs = [], [], []
    for line, row in rows:
        def error(message):
            errors.append((line, message))

        name, sku, code = row.get("name", ""), row.get("sku", "").upper(), row.get("barcode", "")
        if not name or len(name) > 200 or not sku or len(sku) > 40 or len(code) > 64:
            error("Enter a product name, SKU (up to 40 characters) and optional barcode (up to 64).")
        for value in (sku, code):
            if value:
                if value.casefold() in used:
                    error("SKU or barcode already used in this business or file.")
                used.add(value.casefold())
        if code and not barcodes:
            error("Create barcodes permission required.")
        if row.get("cost_price") and not cost:
            error("Cost entry requires view and update cost permissions.")
        category = categories.get(row.get("category", "").casefold())
        sub = children.get((category.pk if category else None, row.get("subcategory", "").casefold()))
        brand = brands.get(row.get("brand", "").casefold())
        if not category or (row.get("subcategory") and not sub) or (row.get("brand") and not brand):
            error("Check the active business category, its subcategory and brand.")
        unit_fields = {key: units.get(row.get(key, "").casefold())
                       for key in ("base_unit", "purchase_unit", "selling_unit")}
        base = unit_fields["base_unit"]
        if not base or any(row.get(k) and not v for k, v in unit_fields.items()):
            error("Use active business unit abbreviations.")
        elif any(unit and unit.pk not in connected(edges, [base.pk]) for unit in unit_fields.values()):
            error("Define a conversion to the base unit first.")
        tax = row.get("tax_type", "").lower() or "vat"
        if tax not in Product.TaxType.values:
            error("Tax type must be vat, exempt or zero.")
        yes = {"1", "true", "yes", "y", "on"}
        expiry = row.get("track_expiry", "").lower()
        if expiry not in yes | {"", "0", "false", "no", "n", "off"}:
            error("Use yes or no for track_expiry.")
        if row.get("is_active", "").lower() not in yes | {""}:
            error("Only active new products can be imported.")
        amounts = {}
        for key, digits in (("selling_price", 2), ("wholesale_price", 2), ("cost_price", 4),
                            ("reorder_level", 3), ("min_stock_level", 3)):
            try:
                amounts[key] = forms.DecimalField(max_digits=14, decimal_places=digits, min_value=0).clean(
                    row.get(key) or ("" if key == "selling_price" else "0"))
            except forms.ValidationError:
                error(f"Invalid {key}. Use a nonnegative amount with at most {digits} decimal places.")
        if errors and errors[-1][0] == line:
            continue
        product = Product(business_entity_id=business, name=name, description=row.get("description", ""),
                          category=category, subcategory=sub, brand=brand, tax_type=tax,
                          track_expiry=category.require_expiry or expiry in yes, **unit_fields,
                          min_stock_level=amounts.pop("min_stock_level"), reorder_level=amounts.pop("reorder_level"))
        result.append((product, ProductVariant(product=product, sku=sku, is_default=True, **amounts), code))
        refs.append([category.pk, sub.pk if sub else None, brand.pk if brand else None, product.track_expiry,
                     *[u.pk if u else None for u in unit_fields.values()]])
    return result, errors, refs


def import_page(request, scope):
    post = request.method == "POST"
    confirm = post and "preview" in request.POST
    form = ImportForm(request.POST if post and not confirm else None, request.FILES if post and not confirm else None)
    ctx = dict(form=form, workspace_revision=scope.revision,
               can_template=catalog._button(request, scope, "catalog:product_import_template", "download_template"))
    identity = [request.user.pk, scope.business_id, scope.branch_id, scope.revision]
    rows = None
    if confirm:
        try:
            owner, rows, previous = signing.loads(request.POST["preview"], salt=SALT, max_age=900)
        except signing.BadSignature as exc:
            raise PermissionDenied("Preview expired or changed. Upload the file again.") from exc
        if owner != identity or request.FILES:
            raise PermissionDenied
    elif post and form.is_valid():
        try:
            rows = read(form.cleaned_data["file"])
        except Exception as exc:
            # Spreadsheet readers use several different exceptions for malformed ZIP/XML data.
            message = str(exc) if type(exc) is ValueError else "Use a valid UTF-8 CSV or single-sheet XLSX file."
            form.add_error("file", message[:180])
    if rows:
        result, errors, refs = validate(request, scope, rows)
        if errors:
            ctx.update(errors=errors[:100], error_count=len(errors))
        elif confirm:
            if refs != previous:
                raise PermissionDenied("Product setup changed. Preview the file again.")
            try:
                with transaction.atomic():
                    for product, variant, code in result:
                        product.save()
                        variant.product = product
                        variant.save()
                        if code:
                            ProductBarcode.objects.create(variant=variant, code=code, is_primary=True)
                        audit.record(audit.Action.CREATE, "catalog", request=request, instance=product,
                                     new={"sku": variant.sku, "business": scope.business_id},
                                     message="Product imported")
            except IntegrityError:
                messages.error(request, "No products imported. Check duplicate identifiers and try again.")
            else:
                messages.success(request, f"Imported {len(result)} products.")
                return redirect(catalog.LIST)
        else:
            token = signing.dumps([identity, rows, refs], salt=SALT, compress=True)
            if len(token) > 1_000_000:
                form.add_error("file", "Split this file into smaller imports.")
            else:
                ctx.update(preview=token, count=len(result), sample=result[:25])
    return render(request, "catalog/workspace_import.html", ctx)
