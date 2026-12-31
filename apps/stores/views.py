from django.contrib import messages
from django.db.models import Q
from django.http import QueryDict
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, JsonResponse
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from apps.audit_logs import services as audit
from apps.core.decorators import access_required
from apps.core.utils import listing_pagination
from apps.accounts import roles
from .business_choices import initial_options
from .forms import setup_hierarchy
from .workspace import current
from .setup_scope import SetupScope, owned_businesses, regulatory_entities

from .forms import (
    BUSINESS_ENTITY_FIELDS, STORE_FIELDS, WAREHOUSE_FIELDS,
    BusinessEntityForm, POSTerminalForm, PrinterForm, PRINTER_FIELDS, StoreForm, WarehouseForm,
)
from .models import (
    BusinessEntity, POSTerminal, Printer, RegistrationDocument, RegistrationVerificationStatus, Store, Warehouse,
)

Action = audit.Action
BACK = "stores:settings"
REGISTRATION_TABS = {"business", "branches", "terminals", "warehouses", "printers"}


def _settings_url(tab="business"):
    if tab not in REGISTRATION_TABS:
        tab = "business"
    return f"{reverse(BACK)}?tab={tab}"


def _listing(request, rows, fields, *, tab=None, selected=None, active=Q(is_active=True)):
    # Bootstrap keeps every panel mounted. Only the submitted tab owns the query.
    params = request.GET.copy() if tab == selected else QueryDict(mutable=True)
    if tab:
        params["tab"] = tab
    q = params.get("q", "").strip()
    status = params.get("status", "")
    filtered = rows
    if q:
        search = Q()
        for field in fields:
            search |= Q(**{f"{field}__icontains": q})
        filtered = filtered.filter(search)
    if status in ("active", "inactive"):
        filtered = filtered.filter(active if status == "active" else ~active)
    result = listing_pagination(request, filtered, params=params)
    total = rows.count() if filtered is not rows else result["page_obj"].paginator.count
    return {**result, "q": q, "status": status, "tab": tab, "total": total}


@access_required()
def settings_view(request):
    scope = SetupScope.for_request(request)
    selected_tab = request.GET.get("tab", "business")
    if selected_tab not in REGISTRATION_TABS:
        selected_tab = "business"
    from apps.core.lifecycle import annotate_usage
    panels = {
        "business": (scope.entities.select_related("registration_document", "primary_owner")
                     .order_by("registered_name", "pk"), ("registered_name", "business_name", "code", "tin")),
        "branches": (scope.stores.select_related("business_entity", "registration_document")
                     .order_by("name", "pk"), ("name", "code", "branch_code", "business_entity__registered_name", "city")),
        "warehouses": (annotate_usage(scope.warehouses).select_related("store__business_entity").order_by("name", "pk"),
                       ("name", "code", "store__name", "store__code", "store__business_entity__registered_name")),
        "printers": (Printer.objects.filter(store__in=scope.stores).select_related(
            "store__business_entity", "terminal").order_by("store__name", "name", "pk"),
            ("name", "store__name", "store__code", "terminal__name", "terminal__code", "connection", "purpose")),
        "terminals": (scope.terminals.prefetch_related("printers").select_related("store", "store__business_entity").order_by("name", "pk"),
                      ("name", "code", "store__name", "store__code", "store__business_entity__registered_name",
                       "store__business_entity__business_name", "store__business_entity__code", "machine_serial_number", "machine_identification_number")),
    }
    listings = {key: _listing(request, rows, fields, tab=key, selected=selected_tab)
                for key, (rows, fields) in panels.items()}
    selected = current(request)
    return render(request, "stores/settings.html", {
        "setup_branch": selected if selected and scope.stores.filter(pk=selected.pk).exists() else None,
        "active_tab": selected_tab, "listings": listings,
        "business_entities": listings["business"]["page_obj"],
        "stores": listings["branches"]["page_obj"],
        "warehouses": listings["warehouses"]["page_obj"],
        "terminals": listings["terminals"]["page_obj"],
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



def _save_registration_document(request, owner, uploaded_file):
    if not uploaded_file:
        return

    lookup = (
        {"business_entity": owner}
        if isinstance(owner, BusinessEntity)
        else {"store": owner}
    )
    with transaction.atomic():
        document = RegistrationDocument.objects.filter(**lookup).first()
        old_name = document.file.name if document else ""
        created = document is None
        if created:
            document = RegistrationDocument(**lookup)

        document.uploaded_by = request.user
        document.file.save(uploaded_file.name, uploaded_file, save=False)
        document.save()

        audit.record(
            Action.CONFIG,
            "stores",
            request=request,
            instance=document,
            old={"document_attached": bool(old_name)},
            new={"document_attached": True},
            message=(
                "Registration supporting document uploaded"
                if created else "Registration supporting document replaced"
            ),
        )
        if old_name:
            storage = document.file.storage
            transaction.on_commit(lambda: storage.delete(old_name))



@access_required()
def business_entity_create(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    form = SetupScope.for_request(request).restrict(BusinessEntityForm(request.POST or None, request.FILES or None))
    if request.method == "POST" and form.is_valid():
        obj = _save(request, form, BUSINESS_ENTITY_FIELDS, {}, "Business entity", created=True)
        _save_registration_document(request, obj, form.cleaned_data.get("registration_document_file"))
        messages.success(request, f"Business entity '{obj}' was created. Assign its primary owner before setting up branches.")
        return redirect(_settings_url("business"))
    return render(request, "form_page.html", {
        "form": form, "title": "Add registered business entity",
        "subtitle": ("Before verifying this business, provide the registered taxpayer name, TIN, "
                     "VAT or non-VAT registration type, registered address and supporting document reference. "
                     "You can save first and complete verification later."),
        "back_url": _settings_url("business"), "submit_label": "Create business entity",
    })


@access_required()
def business_entity_edit(request, pk):
    scope = SetupScope.for_request(request)
    entity = get_object_or_404(scope.entities, pk=pk)
    old = audit.snapshot(entity, BUSINESS_ENTITY_FIELDS)
    form = scope.restrict(BusinessEntityForm(request.POST or None, request.FILES or None, instance=entity))
    if request.method == "POST" and form.is_valid():
        _save(request, form, BUSINESS_ENTITY_FIELDS, old, "Business entity", created=False)
        _save_registration_document(request, entity, form.cleaned_data.get("registration_document_file"))
        messages.success(request, "Business entity details were saved.")
        return redirect(_settings_url("business"))
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit business entity: {entity}",
        "back_url": _settings_url("business"), "submit_label": "Save changes",
    })


@access_required()
def store_create(request):
    scope = SetupScope.for_request(request)
    form = setup_hierarchy(scope.restrict(StoreForm(request.POST or None, request.FILES or None)), scope, current(request))
    if request.method == "POST" and form.is_valid():
        obj = _save(request, form, STORE_FIELDS, {}, "Store", created=True)
        _save_registration_document(request, obj, form.cleaned_data.get("registration_document_file"))
        messages.success(request, f"Store '{obj.name}' was created. Add a warehouse for it next.")
        return redirect(_settings_url("branches"))
    initial_options(form)
    return render(request, "stores/store_form.html", {
        "form": form, "title": "Add store / branch", "search_business": True, "back_url": _settings_url("branches"),
        "submit_label": "Create store", "form_sections": _store_form_sections(form),
    })


@access_required()
def store_edit(request, pk):
    scope = SetupScope.for_request(request)
    store = get_object_or_404(scope.stores, pk=pk)
    old = audit.snapshot(store, STORE_FIELDS)
    form = setup_hierarchy(scope.restrict(StoreForm(request.POST or None, request.FILES or None, instance=store)), scope, current(request))
    if request.method == "POST" and form.is_valid():
        _save(request, form, STORE_FIELDS, old, "Store", created=False)
        _save_registration_document(request, store, form.cleaned_data.get("registration_document_file"))
        messages.success(request, "Store / branch settings were saved.")
        return redirect(_settings_url("branches"))
    if request.user.is_superuser:
        initial_options(form)
    return render(request, "stores/store_form.html", {
        "form": form, "search_business": request.user.is_superuser, "title": f"Edit store / branch: {store.name}", "back_url": _settings_url("branches"),
        "submit_label": "Save changes", "form_sections": _store_form_sections(form),
    })


def _save_location(request, form, old):
    if request.method != "POST" or not form.is_valid():
        return None
    try:
        return _save(request, form, WAREHOUSE_FIELDS, old, "Warehouse", created=not form.instance.pk)
    except IntegrityError:
        # Another request may have claimed this code after form validation.
        if not form.code_conflicts():
            raise
        form.add_error("code", form.duplicate_code)
        return None


@access_required()
def warehouse_create(request):
    scope = SetupScope.for_request(request)
    form = setup_hierarchy(scope.restrict(WarehouseForm(request.POST or None)), scope, current(request))
    obj = _save_location(request, form, {})
    if obj:
        messages.success(request, f"Warehouse '{obj.name}' was created.")
        return redirect(_settings_url("warehouses"))
    return render(request, "form_page.html", {
        "form": form, "title": "Add warehouse / location", "back_url": _settings_url("warehouses"),
        "submit_label": "Create warehouse",
    })


@access_required()
def warehouse_edit(request, pk):
    scope = SetupScope.for_request(request)
    warehouse = get_object_or_404(scope.warehouses, pk=pk)
    old = audit.snapshot(warehouse, WAREHOUSE_FIELDS)
    form = setup_hierarchy(scope.restrict(WarehouseForm(request.POST or None, instance=warehouse)), scope, current(request))
    if _save_location(request, form, old):
        messages.success(request, "Warehouse was saved.")
        return redirect(_settings_url("warehouses"))
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit warehouse: {warehouse.name}", "back_url": _settings_url("warehouses"),
    })


@access_required()
@require_POST
def warehouse_toggle(request, pk):
    warehouse = get_object_or_404(SetupScope.for_request(request).warehouses, pk=pk)
    if warehouse.is_active and warehouse.is_default:
        messages.error(request, "Choose another default warehouse for this store before deactivating this one.")
        return redirect(_settings_url(request.GET.get("tab", "warehouses")))
    old = {"is_active": warehouse.is_active}
    from apps.core.lifecycle import blocked
    if blocked(request, warehouse):
        return redirect(_settings_url("warehouses"))
    warehouse.is_active = not warehouse.is_active
    warehouse.save(update_fields=["is_active"])
    audit.record(Action.CONFIG, "stores", request=request, instance=warehouse, old=old,
                 new={"is_active": warehouse.is_active},
                 message=f"Warehouse {'activated' if warehouse.is_active else 'deactivated'}")
    messages.success(request, f"Warehouse '{warehouse.name}' is now {'active' if warehouse.is_active else 'inactive'}.")
    return redirect(_settings_url(request.GET.get("tab", "warehouses")))


@access_required()
def printer_setup(request, pk=None):
    scope = SetupScope.for_request(request)
    instance = get_object_or_404(Printer, pk=pk, store__in=scope.stores) if pk is not None else None
    fields = PrinterForm.Meta.fields
    old = audit.snapshot(instance, fields) if instance else {}
    form = PrinterForm(request.POST if request.method == "POST" else None, instance=instance,
                       scope=scope, selected=current(request))
    if request.method == "POST" and form.is_valid():
        try:
            _save(request, form, fields, old, "Printer", created=instance is None)
        except IntegrityError:
            if not (Printer.objects.filter(store=form.instance.store, name=form.instance.name).exclude(pk=pk).exists()
                    or (form.instance.terminal_id and Printer.objects.filter(
                        terminal=form.instance.terminal, purpose=form.instance.purpose).exclude(pk=pk).exists())):
                raise
            form.add_error(None, "Printer name or terminal assignment already in use. Refresh and try again.")
        else:
            messages.success(request, "Printer settings saved.")
            return redirect(_settings_url("printers"))
    return render(request, "form_page.html", {
        "form": form, "title": "Edit printer" if instance else "Register printer",
        "back_url": _settings_url("printers"), "submit_label": "Save printer",
    })


@access_required()
def pos_terminal_create(request):
    scope = SetupScope.for_request(request)
    form = setup_hierarchy(scope.restrict(POSTerminalForm(request.POST or None)), scope, current(request))
    if request.method == "POST" and form.is_valid():
        obj = _save(
            request, form,
            ["store", "code", "name", "machine_identification_number",
             "machine_serial_number", "software_license_number", "is_default", "is_active", *PRINTER_FIELDS],
            {}, "POS terminal", created=True,
        )
        messages.success(request, f"POS terminal '{obj.name}' was created.")
        return redirect(_settings_url("terminals"))
    return render(request, "form_page.html", {
        "form": form, "title": "Add POS terminal",
        "back_url": _settings_url("terminals"), "submit_label": "Create terminal",
    })


@access_required()
def pos_terminal_edit(request, pk):
    terminal = get_object_or_404(SetupScope.for_request(request).terminals.select_related("store"), pk=pk)
    fields = [
        "store", "code", "name", "machine_identification_number",
        "machine_serial_number", "software_license_number", "is_default", "is_active", *PRINTER_FIELDS,
    ]
    old = audit.snapshot(terminal, fields)
    scope = SetupScope.for_request(request)
    form = setup_hierarchy(scope.restrict(POSTerminalForm(request.POST or None, instance=terminal)), scope, current(request))
    if request.method == "POST" and form.is_valid():
        _save(request, form, fields, old, "POS terminal", created=False)
        messages.success(request, "POS terminal settings were saved.")
        return redirect(_settings_url("terminals"))
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit POS terminal: {terminal.name}",
        "back_url": _settings_url("terminals"), "submit_label": "Save changes",
    })


@access_required()
@require_GET
def registration_document_view(request, pk):
    document = get_object_or_404(
        RegistrationDocument.objects.select_related("business_entity", "store", "store__business_entity"),
        pk=pk,
    )

    user = request.user
    entity = document.business_entity if document.business_entity_id else document.store.business_entity
    if not user.is_superuser:
        from .business_workspace_session import selected_business_id
        selected = selected_business_id(request)
        if selected is not None and (not entity or entity.pk != selected):
            raise Http404
        if entity and entity.primary_owner_id:
            if not owned_businesses(user).filter(pk=entity.pk).exists():
                raise Http404
        else:
            # Preserve legacy document access only for unclaimed registrations.
            if not user.has_perm("accounts.manage_settings"):
                raise PermissionDenied
            if not user.groups.filter(name=roles.SUPER_ADMIN).exists():
                if not user.store_id or (document.store_id and document.store_id != user.store_id):
                    raise Http404
                if document.business_entity_id and not Store.objects.filter(
                    pk=user.store_id, business_entity_id=document.business_entity_id
                ).exists():
                    raise Http404

    extension = document.file.name.rsplit(".", 1)[-1].lower() if "." in document.file.name else ""
    content_types = {
        "pdf": "application/pdf",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }
    content_type = content_types.get(extension)
    if not content_type:
        raise Http404

    filename = document.file.name.rsplit("/", 1)[-1]
    response = FileResponse(
        document.file.open("rb"),
        as_attachment=False,
        filename=filename,
        content_type=content_type,
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


def _store_form_sections(form):
    groups = [
        ("Branch identity", "Enter the store details and registered taxpayer/branch identity.",
         ["business_entity", "name", "code", "branch_code", "is_head_office", "address", "city", "province", "postal_code", "tin", "phone", "email"]),
        ("POS and store operations", "Currency, VAT display, stock behavior and payment-proof requirements.",
         ["currency_symbol", "vat_rate", "prices_include_tax", "loyalty_amount_per_point", "allow_negative_stock", "is_default", "is_active", "require_digital_payment_proof"]),
        ("Receipt settings", "Configure the customer-facing receipt footer and optional exchange/return policy.",
         ["receipt_policy_enabled", "receipt_policy_text", "receipt_footer"]),
        ("Registration verification", "Keep the internal evidence reference and optional private supporting document together. Uploading a file does not automatically verify the branch.",
         ["registration_document_reference", "registration_document_file", "registration_verification_notes"]),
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
        return redirect(_settings_url(request.GET.get("tab", "business")))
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
    return redirect(_settings_url(request.GET.get("tab", "business")))


@access_required()
@require_POST
def business_entity_verify(request, pk):
    entity = get_object_or_404(SetupScope.for_request(request).entities, pk=pk)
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


@access_required()
@require_POST
def store_verify(request, pk):
    store = get_object_or_404(SetupScope.for_request(request).stores, pk=pk)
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


# Regulatory approval administration

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from apps.core.decorators import access_any
from .forms import RegulatoryApprovalForm
from .models import RegulatoryApproval
from . import regulatory_services


def _approval_queryset_for(user):
    qs = RegulatoryApproval.objects.filter(business_entity__in=regulatory_entities(user)).select_related(
        "business_entity", "store", "terminal", "verified_by"
    )
    store_id = getattr(user, "store_id", None)
    if store_id and not user.has_perm("accounts.manage_settings"):
        store = Store.objects.filter(pk=store_id).select_related("business_entity").first()
        if not store:
            return qs.none()
        qs = qs.filter(
            Q(scope=RegulatoryApproval.Scope.TAXPAYER, business_entity_id=store.business_entity_id)
            | Q(store_id=store_id)
        )
    return qs


def _approval_can_manage(user):
    return user.has_perm("accounts.manage_regulatory_approvals")


@access_required("accounts.manage_regulatory_approvals")
@require_GET
def regulatory_approval_terminal_options(request):
    store_id = request.GET.get("store_id", "").strip()
    if not store_id.isdigit():
        return JsonResponse({"results": []})

    stores = Store.objects.filter(pk=store_id, is_active=True, business_entity__in=regulatory_entities(request.user))
    assigned_store_id = getattr(request.user, "store_id", None)
    if assigned_store_id and not request.user.has_perm("accounts.manage_settings"):
        stores = stores.filter(pk=assigned_store_id)

    store = stores.first()
    if not store:
        return JsonResponse({"results": []})

    terminals = store.terminals.filter(is_active=True).order_by("name", "code")
    return JsonResponse({
        "results": [
            {"id": terminal.pk, "label": f"{terminal.code} — {terminal.name}"}
            for terminal in terminals
        ]
    })


@access_any("accounts.manage_regulatory_approvals", "accounts.verify_regulatory_approvals")
def regulatory_approval_list(request):
    approvals = _approval_queryset_for(request.user)
    status = request.GET.get("status", "").strip()
    scope = request.GET.get("scope", "").strip()
    if status in RegulatoryApproval.Status.values:
        approvals = approvals.filter(status=status)
    if scope in RegulatoryApproval.Scope.values:
        approvals = approvals.filter(scope=scope)
    return render(request, "stores/regulatory_approval_list.html", {
        "approvals": approvals,
        "selected_status": status,
        "selected_scope": scope,
        "can_manage": _approval_can_manage(request.user),
        "can_verify": request.user.has_perm("accounts.verify_regulatory_approvals"),
    })


@access_required("accounts.manage_regulatory_approvals")
def regulatory_approval_create(request):
    form = RegulatoryApprovalForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            data = {field: form.cleaned_data[field] for field in RegulatoryApprovalForm.Meta.fields}
            approval = regulatory_services.create_regulatory_approval(
                user=request.user, data=data, request=request
            )
        except (ValidationError, PermissionDenied) as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Regulatory approval record created as Draft.")
            return redirect("stores:regulatory_approval_list")
    return render(request, "form_page.html", {
        "form": form, "title": "Add regulatory approval",
        "subtitle": "Record the authorization exactly as documented. Creation does not verify or activate it.",
        "back_url": reverse("stores:regulatory_approval_list"),
        "submit_label": "Save as draft",
    })


@access_required("accounts.manage_regulatory_approvals")
def regulatory_approval_edit(request, pk):
    approval = get_object_or_404(_approval_queryset_for(request.user), pk=pk)
    if approval.status in {RegulatoryApproval.Status.REJECTED, RegulatoryApproval.Status.REVOKED}:
        messages.error(request, "Rejected or revoked records are read-only. Create a new approval record instead.")
        return redirect("stores:regulatory_approval_list")
    form = RegulatoryApprovalForm(request.POST or None, instance=approval, user=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            changes = {field: form.cleaned_data[field] for field in RegulatoryApprovalForm.Meta.fields}
            regulatory_services.update_regulatory_approval(
                approval_id=approval.pk, user=request.user, changes=changes, request=request
            )
        except (ValidationError, PermissionDenied) as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Regulatory approval details saved. Changed authorization details may require re-verification.")
            return redirect("stores:regulatory_approval_list")
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit regulatory approval: {approval}",
        "subtitle": "Changing authorization identity details resets verification and suspends linked active invoice series.",
        "back_url": reverse("stores:regulatory_approval_list"),
        "submit_label": "Save changes",
    })


@access_any("accounts.manage_regulatory_approvals", "accounts.verify_regulatory_approvals")
@require_POST
def regulatory_approval_action(request, pk, action):
    approval = get_object_or_404(_approval_queryset_for(request.user), pk=pk)
    notes = request.POST.get("notes", "").strip()
    try:
        if action == "verify":
            regulatory_services.verify_regulatory_approval(
                approval_id=pk, user=request.user, notes=notes, request=request
            )
            message = "Regulatory approval verified."
        elif action == "reject":
            regulatory_services.reject_regulatory_approval(
                approval_id=pk, user=request.user, notes=notes, request=request
            )
            message = "Regulatory approval rejected."
        elif action == "activate":
            regulatory_services.set_regulatory_approval_active(
                approval_id=pk, user=request.user, active=True, request=request
            )
            message = "Regulatory approval activated."
        elif action == "deactivate":
            regulatory_services.set_regulatory_approval_active(
                approval_id=pk, user=request.user, active=False, request=request
            )
            message = "Regulatory approval deactivated."
        elif action == "revoke":
            regulatory_services.revoke_regulatory_approval(
                approval_id=pk, user=request.user, notes=notes, request=request
            )
            message = "Regulatory approval revoked."
        else:
            raise Http404
    except PermissionDenied:
        raise
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(request, message)
    return redirect("stores:regulatory_approval_list")

@access_required("accounts.manage_settings")
def business_entity_assign_owner(request, pk):
    from django import forms
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError
    from django.http import HttpResponseNotAllowed
    from apps.accounts.business_access import claim_existing_business_entity

    if not request.user.is_superuser or not request.user.is_active:
        raise PermissionDenied
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    entity = get_object_or_404(BusinessEntity, pk=pk, is_active=True, primary_owner__isnull=True)

    class OwnerForm(forms.Form):
        owner = forms.ModelChoiceField(
            queryset=eligible_owner_users(),
            label="Primary owner",
            widget=forms.HiddenInput(),
            help_text="Select an active Business Owner account.",
        )

    form = OwnerForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            claim_existing_business_entity(actor=request.user, business_entity=entity,
                                           owner=form.cleaned_data["owner"])
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Primary owner assigned successfully.")
            return redirect(_settings_url("business"))
    selected = form["owner"].value()
    selected_user = eligible_owner_users().filter(pk=selected).first() if str(selected).isdecimal() and len(str(selected)) <= 19 else None
    return render(request, "stores/assign_owner.html", {"form": form, "entity": entity, "selected_user": selected_user,
                                                         "back_url": _settings_url("business")})


@access_required()
@require_GET
def business_administrators(request, pk):
    from apps.accounts.business_access import can_manage_business_administrators
    from apps.accounts.business_user_scope import business_user_scope

    entities, selected = business_user_scope(request)
    entity = get_object_or_404(entities.select_related("primary_owner"), pk=pk)
    from django.db.models import Count
    memberships = entity.memberships.select_related("user").annotate(permission_count=Count("permission_grants")).order_by("role", "user__username")
    from django.utils import timezone
    can_manage = can_manage_business_administrators(request.user, entity)
    invitations = entity.administratorinvitation_set.filter(
        expires_at__gt=timezone.now()).order_by("email") if can_manage else ()
    pagination = _listing(request, memberships, ("user__username", "user__first_name", "user__last_name"),
                          active=Q(is_active=True, user__is_active=True))
    return render(request, "stores/business_administrators.html", {
        **pagination,
        "invitations": invitations, "selected_business": selected,
        "entity": entity, "memberships": pagination["page_obj"],
        "can_manage": can_manage,
    })

@access_required()
@require_GET
def business_administrator_index(request):
    from apps.accounts.business_user_scope import business_user_scope

    entities, selected = business_user_scope(request)
    if selected:
        return redirect("stores:business_administrators", pk=selected.pk)
    entities = entities.select_related("primary_owner").order_by("registered_name", "pk")
    if not request.user.is_active or (not request.user.is_superuser and not entities.exists()):
        raise PermissionDenied
    pagination = _listing(request, entities, ("registered_name", "code", "primary_owner__username",
                                              "primary_owner__first_name", "primary_owner__last_name"))
    return render(request, "stores/business_administrator_index.html", {**pagination, "entities": pagination["page_obj"]})

@access_required()
def business_administrator_add(request, pk):
    from django import forms
    from django.contrib.auth import get_user_model
    from django.core.exceptions import ValidationError
    from django.http import HttpResponseNotAllowed
    from apps.accounts.business_access import business_entities_for_user, add_business_administrator, can_manage_business_administrators

    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    entity = get_object_or_404(business_entities_for_user(request.user), pk=pk)
    if not can_manage_business_administrators(request.user, entity):
        raise PermissionDenied

    def eligible_users(business):
        return eligible_administrator_users(request.user, business)

    class AdministratorForm(forms.Form):
        user = forms.ModelChoiceField(queryset=eligible_users(entity),
            label="Administrator", widget=forms.HiddenInput())

    initial = {}
    if request.method == "GET" and request.GET.get("user", "").isdecimal():
        candidate = eligible_users(entity).filter(pk=request.GET["user"]).first()
        if candidate is not None:
            initial["user"] = candidate.pk
    form = AdministratorForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                locked = get_object_or_404(BusinessEntity.objects.select_for_update(), pk=entity.pk, is_active=True)
                if not can_manage_business_administrators(request.user, locked):
                    raise PermissionDenied
                candidate = eligible_users(locked).filter(pk=form.cleaned_data["user"].pk).first()
                if candidate is None:
                    raise ValidationError("This account is no longer eligible.")
                add_business_administrator(actor=request.user, business_entity=locked, user=candidate)
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Administrator membership granted.")
            return redirect("stores:business_administrators", pk=entity.pk)
    selected = None
    selected_id = str(form["user"].value() or "")
    if selected_id.isdecimal() and len(selected_id) <= 19:
        selected = eligible_users(entity).filter(pk=selected_id).first()
    return render(request, "stores/add_administrator.html", {
        "entity": entity, "form": form, "selected_user": selected,
    })

@access_required()
@require_POST
def business_administrator_remove(request, pk, membership_pk):
    from apps.accounts.business_access import business_entities_for_user, deactivate_business_membership, can_manage_business_administrators

    entity = get_object_or_404(business_entities_for_user(request.user), pk=pk)
    if not can_manage_business_administrators(request.user, entity):
        raise PermissionDenied
    membership = get_object_or_404(entity.memberships.select_related("user"),
        pk=membership_pk, role="administrator", is_active=True)
    try:
        deactivate_business_membership(actor=request.user, business_entity=entity, user=membership.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(request, "Administrator membership deactivated.")
    return redirect("stores:business_administrators", pk=entity.pk)


@access_required()
def business_administrator_permissions(request, pk, membership_pk):
    from django import forms
    from django.core.exceptions import ValidationError
    from django.http import HttpResponseNotAllowed
    from apps.accounts.business_access import business_entities_for_user, can_manage_business_administrators
    from apps.accounts.business_permissions import BusinessPermission
    from apps.accounts.business_permission_service import replace_business_permissions

    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    entity = get_object_or_404(business_entities_for_user(request.user), pk=pk)
    if not can_manage_business_administrators(request.user, entity):
        raise PermissionDenied
    member = get_object_or_404(entity.memberships.select_related("user").filter(
        role="administrator", is_active=True, user__is_active=True,
    ).exclude(user_id=entity.primary_owner_id), pk=membership_pk)

    class PermissionForm(forms.Form):
        permissions = forms.MultipleChoiceField(
            required=False, choices=[
                (category, [(p.value, p.name.replace("_", " ").title()) for p in BusinessPermission
                            if p.value.split(".")[0] in prefixes])
                for category, prefixes in (
                    ("Business configuration", {"settings", "branches", "warehouses", "terminals"}),
                    ("Personnel", {"personnel", "staff_access"}),
                    ("Inventory and purchasing", {"inventory", "purchases", "suppliers"}),
                    ("Sales and catalog", {"sales", "catalog", "pricing", "promotions"}),
                    ("Finance and compliance", {"expenses", "payments", "reports", "readings", "audit", "regulatory"}),
                )
            ],
            widget=forms.CheckboxSelectMultiple,
        )

    form = PermissionForm(request.POST if request.method == "POST" else None,
                          initial={"permissions": list(member.permission_grants.values_list("code", flat=True))})
    if request.method == "POST" and form.is_valid():
        try:
            replace_business_permissions(actor=request.user, business_entity=entity,
                                         membership_id=member.pk, codes=form.cleaned_data["permissions"])
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Business administrator permissions updated.")
            return redirect("stores:business_administrators", pk=entity.pk)
    return render(request, "stores/business_administrator_permissions.html",
                  {"entity": entity, "member": member, "form": form,
                   "permission_groups": form.fields["permissions"].choices,
                   "selected_permissions": form["permissions"].value() or []})


def eligible_administrator_users(actor, business):
    from django.contrib.auth import get_user_model
    users = get_user_model().objects.filter(is_active=True, is_superuser=False)
    users = users.exclude(pk=business.primary_owner_id).exclude(
        pk__in=business.memberships.filter(is_active=True).values("user_id"))
    if not actor.is_superuser:
        users = users.filter(pk__in=business.staff_memberships.filter(
            is_active=True, lifecycle_status="active").values("user_id"))
    return users.order_by("username")



@access_required()
@require_GET
def administrator_user_options(request, pk):
    from apps.accounts.business_access import business_entities_for_user, can_manage_business_administrators
    from apps.accounts.user_selector import search_user_options

    entity = get_object_or_404(business_entities_for_user(request.user), pk=pk)
    if not can_manage_business_administrators(request.user, entity):
        raise PermissionDenied
    response = JsonResponse(search_user_options(eligible_administrator_users(request.user, entity),
                                               entity, request.GET.get("q", ""), request.GET.get("page", "1")))
    response["Cache-Control"] = "private, no-store"
    return response


def eligible_owner_users():
    from django.contrib.auth import get_user_model
    return get_user_model().objects.filter(is_active=True, is_superuser=False, groups__name__in=[roles.OWNER, roles.BUSINESS_OWNER]).distinct().order_by("username")


@access_required("accounts.manage_settings")
@require_GET
def owner_user_options(request, pk):
    from django.http import JsonResponse
    from apps.accounts.user_selector import search_user_options
    if not request.user.is_superuser or not request.user.is_active:
        raise PermissionDenied
    entity = get_object_or_404(BusinessEntity, pk=pk, is_active=True, primary_owner__isnull=True)
    response = JsonResponse(search_user_options(eligible_owner_users(), entity, request.GET.get("q", ""), request.GET.get("page", "1")))
    response["Cache-Control"] = "private, no-store"
    return response


@access_required()
@require_POST
def business_administrator_purge(request, pk, membership_pk):
    from apps.accounts.business_access import (
        business_entities_for_user, can_manage_business_administrators,
        remove_business_administrator,
    )
    from django.db.models.deletion import ProtectedError

    entity = get_object_or_404(business_entities_for_user(request.user), pk=pk)
    if not can_manage_business_administrators(request.user, entity):
        raise PermissionDenied
    membership = get_object_or_404(entity.memberships.select_related("user"),
        pk=membership_pk, role="administrator", is_active=False)
    try:
        remove_business_administrator(actor=request.user, business_entity=entity, user=membership.user)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    except ProtectedError:
        messages.error(request, "This assignment has protected history and cannot be removed.")
    else:
        messages.success(request, "Administrator assignment removed. User account retained.")
    return redirect("stores:business_administrators", pk=entity.pk)
