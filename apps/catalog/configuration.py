"""Catalog setup shared by the selected business's branches."""
from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from apps.audit_logs import services as audit
from apps.core.catalog_config import visible
from apps.core.forms import BootstrapFormMixin
from apps.core.lifecycle import annotate_usage, reason
from apps.core.utils import listing_pagination
from .forms import CategoryForm, SubcategoryForm, BrandForm, UnitForm
from .models import Category, Subcategory, Brand, UnitOfMeasurement, UnitConversion, Product

UNITS = ("base_unit", "purchase_unit", "selling_unit")


class RuleForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = UnitConversion
        fields = ("from_unit", "to_unit", "factor")
        help_texts = {"factor": "For 1 case containing 24 pieces, select Case, Piece and enter 24."}


class WorkspaceCategoryForm(CategoryForm):
    class Meta(CategoryForm.Meta):
        fields = [*CategoryForm.Meta.fields, "require_expiry"]


CONFIG = {
    "categories": (WorkspaceCategoryForm, "category", "Categories", "Use a short code as the prefix for generated SKUs."),
    "subcategories": (SubcategoryForm, "subcategory", "Subcategories", "Group related products under an active category."),
    "brands": (BrandForm, "brand", "Brands", "Keep product brands consistent across branches."),
    "units": (UnitForm, "unit", "Units", "Allow decimals for products sold by weight or volume."),
    "conversions": (RuleForm, "conversion", "Unit conversions", "Define one direction. The reverse is calculated automatically."),
}


def owned(model, business):
    if model == Subcategory:
        return model.objects.filter(category__business_entity_id=business).select_related("category")
    if model == UnitConversion:
        return model.objects.filter(from_unit__business_entity_id=business, to_unit__business_entity_id=business,
                                    product__isnull=True).select_related("from_unit", "to_unit")
    return model.objects.filter(business_entity_id=business)


def choices(query, business):
    """Legacy references remain selectable only when already used by this business."""
    products = Product.objects.filter(business_entity_id=business)
    if query.model == Subcategory:
        return query.filter(category__is_active=True).filter(
            Q(category__business_entity_id=business)
            | Q(category__business_entity__isnull=True, pk__in=products.values("subcategory_id")))
    fields = UNITS if query.model == UnitOfMeasurement else (query.model._meta.model_name,)
    legacy = Q(pk__in=[])
    for field in fields:
        legacy |= Q(pk__in=products.values(field + "_id"))
    return query.filter(Q(business_entity_id=business) | (Q(business_entity__isnull=True) & legacy))


def connected(edges, start):
    found = set(start)
    while True:
        previous = len(found)
        for a, b in edges:
            if a in found or b in found:
                found.update((a, b))
        if len(found) == previous:
            return found


def locked_units(business):
    """Keep conversion groups stable while a product uses multiple units."""
    products = Product.objects.filter(business_entity_id=business).filter(
        (Q(purchase_unit__isnull=False) & ~Q(purchase_unit=F("base_unit"))) |
        (Q(selling_unit__isnull=False) & ~Q(selling_unit=F("base_unit"))))
    used = set(products.values_list("base_unit_id", flat=True).distinct())
    if not used:
        return used
    edges = list(owned(UnitConversion, business).values_list("from_unit_id", "to_unit_id"))
    return connected(edges, used)


def version(obj, scope, resource):
    return signing.Signer(salt="catalog.config.v1").sign_object(
        [scope.business_id, scope.revision, resource, obj.pk, obj.updated_at.isoformat() if obj.pk else None])


def handle(request, scope, contract, pk):
    resource, action = contract.resource, contract.action
    form_class, prefix, title, hint = CONFIG[resource]
    model = form_class._meta.model
    business = scope.business_id
    rows = owned(model, business)
    route = "catalog:" + prefix + "_"
    home = route + "list"
    rules = model == UnitConversion
    ctx = dict(title=title, hint=hint, resource=resource, revision=scope.revision, home=home,
               singular="unit conversion" if rules else prefix, create=route+"create", edit=route+"edit",
               toggle=route+"toggle", delete=route+("remove" if rules else "delete"))
    if action == "view":
        q = request.GET.get("q", "").strip()[:100]
        status = request.GET.get("status", "")
        if rules:
            if q:
                rows = rows.filter(Q(from_unit__name__icontains=q) | Q(to_unit__name__icontains=q)
                                   | Q(from_unit__abbreviation__icontains=q) | Q(to_unit__abbreviation__icontains=q))
        else:
            if q:
                match = Q(name__icontains=q)
                if model == Category:
                    match |= Q(code__icontains=q)
                elif model == Subcategory:
                    match |= Q(category__name__icontains=q)
                elif model == UnitOfMeasurement:
                    match |= Q(abbreviation__icontains=q)
                rows = rows.filter(match)
            if model == Subcategory:
                ctx["parents"] = owned(Category, business)
                parent = request.GET.get("category")
                if parent:
                    rows = rows.filter(category_id=parent) if parent.isascii() and parent.isdigit() and len(parent) < 19 else rows.none()
            if model == Category and request.GET.get("expiry_tracking") in ("tracked", "not_tracked"):
                rows = rows.filter(require_expiry=request.GET["expiry_tracking"] == "tracked")
            if status in ("active", "inactive"):
                rows = rows.filter(is_active=status == "active")
            rows = annotate_usage(annotate_usage(rows), deleting=True)
        ctx.update(listing_pagination(request, rows), q=q, status=status)
        for op in ("create", "update", "delete", "status"):
            ctx["can_" + op] = False if rules and op == "status" else visible(request.user, scope, home, op)
        locked = locked_units(business) if rules and (ctx['can_update'] or ctx['can_delete']) else set()
        for row in ctx["page_obj"]:
            if rules and row.from_unit_id in locked:
                row.delete_reason = 'A product uses this conversion group.'
                row.edit_reason = row.delete_reason
            row.token = version(row, scope, resource)
            if model == Subcategory and not row.category.is_active:
                row.usage_reason = "Activate the parent category first."
        return render(request, "catalog/configuration.html", ctx)

    post = request.method == "POST"
    if post:
        rows = rows.select_for_update()
    obj = get_object_or_404(rows, pk=pk) if pk else model()
    if not pk and model not in (Subcategory, UnitConversion):
        obj.business_entity_id = business
    token = version(obj, scope, resource)
    if post and request.POST.get("version") != token:
        raise PermissionDenied("The record changed. Reopen the page.")
    if action in ("delete", "status"):
        deleting = action == "delete"
        problem = reason(obj, deleting)
        if rules and obj.from_unit_id in locked_units(business):
            problem = "This conversion group is in use by a product."
        if model == Subcategory and not deleting and not obj.is_active and not obj.category.is_active:
            problem = "Activate the parent category first."
        if problem:
            messages.error(request, problem)
        elif deleting:
            try:
                with transaction.atomic():
                    audit.record(audit.Action.DELETE, "catalog", request=request, instance=obj,
                                 old={"label": str(obj), "business_id": business}, message="Deleted " + prefix)
                    obj.delete()
            except ProtectedError:
                messages.error(request, "This record is in use.")
            else:
                messages.success(request, "Record deleted.")
        else:
            obj.is_active = not obj.is_active
            obj.save(update_fields=["is_active", "updated_at"])
            audit.record(audit.Action.UPDATE, "catalog", request=request, instance=obj,
                         old={"is_active": not obj.is_active}, new={"is_active": obj.is_active})
            messages.success(request, "Status updated.")
        return redirect(home)

    form = form_class(request.POST if post else None, instance=obj)
    for key in ("is_active", "image", "logo"):
        form.fields.pop(key, None)
    if model == Subcategory:
        form.fields["category"].queryset = owned(Category, business).filter(is_active=True)
        if pk and obj.products.exists():
            form.fields["category"].disabled = True
    if model == UnitOfMeasurement and pk and (reason(obj, True) or reason(obj)):
        for key in ("abbreviation", "allow_decimal"):
            form.fields[key].disabled = True
            form.fields[key].help_text = "Locked because this unit is already in use."
    if rules:
        for key in ("from_unit", "to_unit"):
            form.fields[key].queryset = owned(UnitOfMeasurement, business).filter(is_active=True)
        if pk and obj.from_unit_id in locked_units(business):
            messages.error(request, "A product uses this conversion group. Keep its existing factors.")
            return redirect(home)
    if post and set(request.POST) - set(form.fields) - {"csrfmiddlewaretoken", "workspace_revision", "version"}:
        raise PermissionDenied
    old = audit.snapshot(obj, list(form.fields)) if pk else {}
    if post and form.is_valid():
        if rules:
            edges = list(rows.exclude(pk=pk).values_list("from_unit_id", "to_unit_id"))
            if obj.to_unit_id in connected(edges, [obj.from_unit_id]):
                form.add_error(None, "These units are already connected. Edit the existing conversion instead.")
        else:
            for field in ("name", "code", "abbreviation"):
                if field in form.fields and model != Subcategory and rows.exclude(pk=pk).filter(
                        **{field + "__iexact": getattr(obj, field)}).exists():
                    form.add_error(field, "Already in use by this business.")
        if not form.errors:
            try:
                with transaction.atomic():
                    saved = form.save()
                    audit.record(audit.Action.UPDATE if pk else audit.Action.CREATE, "catalog",
                                 request=request, instance=saved, old=old,
                                 new=audit.snapshot(saved, list(form.fields)), message=title + " saved")
            except IntegrityError:
                form.add_error(None, "Unable to save. Check for a duplicate record.")
            else:
                messages.success(request, f"{saved} saved.")
                return redirect(home)
    return render(request, "catalog/configuration.html", dict(ctx, form=form, version=token, editing=bool(pk)))
