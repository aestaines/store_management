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
    return render(request, "stores/store_form.html", {
        "form": form, "title": "Add store / branch", "back_url": reverse(BACK),
        "submit_label": "Create store", "form_sections": _store_form_sections(form),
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
    return render(request, "stores/store_form.html", {
        "form": form, "title": f"Edit store / branch: {store.name}", "back_url": reverse(BACK),
        "submit_label": "Save changes", "form_sections": _store_form_sections(form),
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


def _store_form_sections(form):
    groups = [
        ("Branch identity", "Enter the store details and registered taxpayer/branch identity.",
         ["name", "code", "business_entity", "branch_code", "is_head_office", "address", "city", "province", "postal_code", "tin", "phone", "email"]),
        ("POS and store operations", "Currency, VAT display, stock behavior and payment-proof requirements.",
         ["currency_symbol", "vat_rate", "prices_include_tax", "loyalty_amount_per_point", "allow_negative_stock", "is_default", "is_active", "require_digital_payment_proof"]),
        ("Receipt settings", "Configure the customer-facing receipt footer and optional exchange/return policy.",
         ["receipt_policy_enabled", "receipt_policy_text", "receipt_footer"]),
        ("Registration verification", "Internal reference to branch evidence checked by an authorized user. This does not upload a document.",
         ["registration_document_reference", "registration_verification_notes"]),
    ]
    return [
        {"title": title, "description": description, "fields": [form[name] for name in names if name in form.fields]}
        for title, description, names in groups
    ]


def _verify_registration(request, obj, label, missing_fields):
    if missing_fields:
        messages.error(
            request,
            f"{label} cannot be verified yet. Complete: " + ", ".join(missing_fields) + ".",
        )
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
    if not entity.registration_document_reference.strip():
        missing.append("supporting registration document reference")
    return _verify_registration(request, entity, "Business entity", missing)


@access_required("accounts.manage_settings")
@require_POST
def store_verify(request, pk):
    store = get_object_or_404(Store, pk=pk)
    missing = []
    if not store.business_entity_id:
        missing.append("assigned Business Entity")
    elif store.business_entity.registration_verification_status != RegistrationVerificationStatus.VERIFIED:
        missing.append("Business Entity marked as Verified")
    if not store.address.strip():
        missing.append("registered branch address")
    if not store.city.strip():
        missing.append("registered branch city / municipality")
    if not store.province.strip():
        missing.append("registered branch province")
    if not store.registration_document_reference.strip():
        missing.append("supporting branch registration document reference")
    return _verify_registration(request, store, "Branch", missing)
