from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.audit_logs import services as audit
from apps.core.decorators import access_required

from .forms import (
    BUSINESS_ENTITY_FIELDS, STORE_FIELDS, WAREHOUSE_FIELDS,
    BusinessEntityForm, POSTerminalForm, StoreForm, WarehouseForm,
)
from .models import (
    BusinessEntity, POSTerminal, RegistrationVerificationStatus, Store, Warehouse,
)

Action = audit.Action
BACK = "stores:settings"


@access_required("accounts.manage_settings")
def settings_view(request):
    return render(request, "stores/settings.html", {
        "business_entities": BusinessEntity.objects.all(),
        "stores": Store.objects.select_related("business_entity").all(),
        "warehouses": Warehouse.objects.select_related("store"),
        "terminals": POSTerminal.objects.select_related("store", "store__business_entity"),
    })


def _save(request, form, fields, old, label, created):
    with transaction.atomic():
        obj = form.save()
        new = audit.snapshot(obj, fields)
        if created:
            audit.record(Action.CONFIG, "stores", request=request, instance=obj, new=new,
                         message=f"{label} created")
        else:
            o, n = audit.changed_fields(old, new)
            if n:
                audit.record(Action.CONFIG, "stores", request=request, instance=obj, old=o, new=n,
                             message=f"{label} updated")
    return obj


@access_required("accounts.manage_settings")
def business_entity_create(request):
    form = BusinessEntityForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = _save(request, form, BUSINESS_ENTITY_FIELDS, {}, "Business entity", created=True)
        messages.success(request, f"Business entity '{obj}' was created. You can now assign its stores and branches.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": "Add registered business entity",
        "back_url": reverse(BACK), "submit_label": "Create business entity",
    })


@access_required("accounts.manage_settings")
def business_entity_edit(request, pk):
    entity = get_object_or_404(BusinessEntity, pk=pk)
    old = audit.snapshot(entity, BUSINESS_ENTITY_FIELDS)
    form = BusinessEntityForm(request.POST or None, instance=entity)
    if request.method == "POST" and form.is_valid():
        _save(request, form, BUSINESS_ENTITY_FIELDS, old, "Business entity", created=False)
        messages.success(request, "Business entity details were saved.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit business entity: {entity}",
        "back_url": reverse(BACK), "submit_label": "Save changes",
    })


@access_required("accounts.manage_settings")
def store_create(request):
    form = StoreForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = _save(request, form, STORE_FIELDS, {}, "Store", created=True)
        messages.success(request, f"Store '{obj.name}' was created. Add a warehouse for it next.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": "Add store / branch", "back_url": reverse(BACK), "submit_label": "Create store",
    })


@access_required("accounts.manage_settings")
def store_edit(request, pk):
    store = get_object_or_404(Store, pk=pk)
    old = audit.snapshot(store, STORE_FIELDS)
    form = StoreForm(request.POST or None, instance=store)
    if request.method == "POST" and form.is_valid():
        _save(request, form, STORE_FIELDS, old, "Store", created=False)
        messages.success(request, "Store / branch settings were saved.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit store / branch: {store.name}", "back_url": reverse(BACK),
    })


@access_required("accounts.manage_settings")
def warehouse_create(request):
    form = WarehouseForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = _save(request, form, WAREHOUSE_FIELDS, {}, "Warehouse", created=True)
        messages.success(request, f"Warehouse '{obj.name}' was created.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": "Add warehouse / location", "back_url": reverse(BACK),
        "submit_label": "Create warehouse",
    })


@access_required("accounts.manage_settings")
def warehouse_edit(request, pk):
    warehouse = get_object_or_404(Warehouse, pk=pk)
    old = audit.snapshot(warehouse, WAREHOUSE_FIELDS)
    form = WarehouseForm(request.POST or None, instance=warehouse)
    if request.method == "POST" and form.is_valid():
        _save(request, form, WAREHOUSE_FIELDS, old, "Warehouse", created=False)
        messages.success(request, "Warehouse was saved.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit warehouse: {warehouse.name}", "back_url": reverse(BACK),
    })


@access_required("accounts.manage_settings")
@require_POST
def warehouse_toggle(request, pk):
    warehouse = get_object_or_404(Warehouse, pk=pk)
    if warehouse.is_active and warehouse.is_default:
        messages.error(request, "Choose another default warehouse for this store before deactivating this one.")
        return redirect(BACK)
    old = {"is_active": warehouse.is_active}
    warehouse.is_active = not warehouse.is_active
    warehouse.save(update_fields=["is_active"])
    audit.record(Action.CONFIG, "stores", request=request, instance=warehouse, old=old,
                 new={"is_active": warehouse.is_active},
                 message=f"Warehouse {'activated' if warehouse.is_active else 'deactivated'}")
    messages.success(request, f"Warehouse '{warehouse.name}' is now {'active' if warehouse.is_active else 'inactive'}.")
    return redirect(BACK)


@access_required("accounts.manage_settings")
def pos_terminal_create(request):
    form = POSTerminalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        obj = _save(
            request, form,
            ["store", "code", "name", "machine_identification_number",
             "machine_serial_number", "software_license_number", "is_default", "is_active"],
            {}, "POS terminal", created=True,
        )
        messages.success(request, f"POS terminal '{obj.name}' was created.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": "Add POS terminal",
        "back_url": reverse(BACK), "submit_label": "Create terminal",
    })


@access_required("accounts.manage_settings")
def pos_terminal_edit(request, pk):
    terminal = get_object_or_404(POSTerminal.objects.select_related("store"), pk=pk)
    fields = [
        "store", "code", "name", "machine_identification_number",
        "machine_serial_number", "software_license_number", "is_default", "is_active",
    ]
    old = audit.snapshot(terminal, fields)
    form = POSTerminalForm(request.POST or None, instance=terminal)
    if request.method == "POST" and form.is_valid():
        _save(request, form, fields, old, "POS terminal", created=False)
        messages.success(request, "POS terminal settings were saved.")
        return redirect(BACK)
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit POS terminal: {terminal.name}",
        "back_url": reverse(BACK), "submit_label": "Save changes",
    })


def _verify_registration(request, obj, label, identity_complete):
    if not identity_complete:
        messages.error(request, "Complete the required registered identity details before verification.")
        return redirect(BACK)
    if not obj.registration_document_reference.strip():
        messages.error(request, "Add an internal supporting-document reference before verification.")
        return redirect(BACK)
    old = {
        "registration_verification_status": obj.registration_verification_status,
        "registration_verified_at": obj.registration_verified_at.isoformat() if obj.registration_verified_at else None,
        "registration_verified_by": str(obj.registration_verified_by) if obj.registration_verified_by else None,
    }
    obj.registration_verification_status = RegistrationVerificationStatus.VERIFIED
    obj.registration_verified_at = timezone.now()
    obj.registration_verified_by = request.user
    obj.save(update_fields=[
        "registration_verification_status", "registration_verified_at", "registration_verified_by",
    ])
    new = {
        "registration_verification_status": obj.registration_verification_status,
        "registration_verified_at": obj.registration_verified_at.isoformat(),
        "registration_verified_by": str(request.user),
    }
    audit.record(Action.CONFIG, "stores", request=request, instance=obj, old=old, new=new,
                 message=f"{label} registration identity verified")
    messages.success(request, f"{label} registration identity marked as verified.")
    return redirect(BACK)


@access_required("accounts.manage_settings")
@require_POST
def business_entity_verify(request, pk):
    entity = get_object_or_404(BusinessEntity, pk=pk)
    missing = []
    if not entity.registered_name.strip():
        missing.append("registered taxpayer name")
    if not entity.tin.strip():
        missing.append("TIN")
    if entity.tax_registration_status == "unspecified":
        missing.append("VAT / Non-VAT registration status")
    if not entity.registered_address.strip():
        missing.append("registered address")
    if missing:
        messages.error(
            request,
            "Business entity cannot be verified yet. Please complete: " + ", ".join(missing) + ". "
            "Open Edit Business Entity, save the details, then try again.",
        )
        return redirect(BACK)
    return _verify_registration(request, entity, "Business entity", True)


@access_required("accounts.manage_settings")
@require_POST
def store_verify(request, pk):
    store = get_object_or_404(Store, pk=pk)
    complete = bool(
        store.business_entity_id
        and store.business_entity.registration_verification_status == RegistrationVerificationStatus.VERIFIED
        and store.address.strip()
        and store.city.strip()
        and store.province.strip()
    )
    return _verify_registration(request, store, "Branch", complete)
