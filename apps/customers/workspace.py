from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.audit_logs import services as audit
from apps.core import store_customers as policy
from apps.core.crud import apply_search, render_list
from apps.core.lifecycle import reason
from apps.core.tables import Column, choice_filter
from .forms import CustomerForm
from .models import Customer

CONTACT = ("name", "phone", "email", "address", "notes")
META = {"workspace_revision", "version", "csrfmiddlewaretoken"}


class DirectoryForm(CustomerForm):
    class Meta(CustomerForm.Meta):
        fields = CONTACT + ("discount_percent", "statutory_discount_type", "statutory_id_last4",
                            "statutory_id_verified", "bnpc_id_verified", "bnpc_booklet_verified")


def directory(request, scope, route, pk):
    def can(action):
        return policy.visible(request.user, scope, action)

    rows = Customer.objects.filter(business_entity_id=scope.business_id)
    if route == "customers:customer_list":
        from .portal_policy import owner_allowed
        toolbar = ([{"url": "customer_portal:manage", "icon": "fa-users", "label": "Customer connections"}]
                   if owner_allowed(request.user, scope) else [])
        from .branding import allowed as branding_allowed
        from .models import CustomerStorefront
        if branding_allowed(request.user, scope) and CustomerStorefront.objects.filter(
                business_id=scope.business_id, branch_id=scope.branch_id).exists():
            toolbar.append({"url": "customer_portal:branding", "icon": "fa-image", "label": "Storefront branding"})
        rows = apply_search(rows, request.GET.get("q"), ["name", "phone", "email"])
        status = request.GET.get("status")
        if status in ("active", "inactive"):
            rows = rows.filter(is_active=status == "active")
        return render_list(
            request, rows.order_by("name", "pk"), title="Customers", icon="fa-address-book",
            subtitle="Shared across branches of this business", search_placeholder="Search name, phone or email",
            create_url=reverse("customers:customer_create") if can(policy.CREATE) else None,
            create_label="Add customer", per_page=25, toolbar=toolbar,
            filters=[choice_filter(request, "status", "Any status", [("active", "Active"), ("inactive", "Inactive")])],
            columns=[Column("Name", "name", "link", link="customers:customer_detail"),
                     Column("Phone", "phone"), Column("Email", "email"),
                     Column("Discount %", "discount_percent", "qty", "end"),
                     Column("Points", "loyalty_points", align="end"), Column("Status", "is_active", "bool")],
            actions=[{"label": "View", "url": "customers:customer_detail", "icon": "fa-eye"}],
            empty_text="No customers found. Walk-in sales do not require registration.")

    post = request.method == "POST"
    if post:
        rows = rows.select_for_update()
    obj = get_object_or_404(rows, pk=pk) if pk else Customer(business_entity_id=scope.business_id)
    version = signing.Signer(salt="customers.directory").sign_object(
        ["customers:customer_detail" if route == "customers:customer_toggle" else route, scope.revision, pk, obj.updated_at.isoformat() if pk else None])
    if post and request.POST.get("version") != version:
        raise PermissionDenied("Reopen this customer before saving.")
    ctx = dict(customer=obj, revision=scope.revision, version=version)
    if route == "customers:customer_detail":
        ctx.update(edit=can(policy.UPDATE), toggle=can(policy.STATUS), blocked=reason(obj))
        from .credit import owner_allowed as credit_owner_allowed
        ctx["manage_credit"] = credit_owner_allowed(request.user, scope)
        from .portal_policy import owner_allowed
        from .models import CustomerRelationship
        if owner_allowed(request.user, scope):
            ctx["portal_connection"] = CustomerRelationship.objects.filter(
                customer=obj, business_id=scope.business_id).first()
        return render(request, "customers/workspace.html", ctx)
    if route == "customers:customer_toggle":
        if set(request.POST) - META:
            raise PermissionDenied
        blocked = reason(obj)
        if blocked:
            messages.error(request, blocked)
        else:
            obj.is_active = not obj.is_active
            obj.save(update_fields=["is_active", "updated_at"])
            audit.record(audit.Action.UPDATE, "customers", request=request, instance=obj,
                         old={"is_active": not obj.is_active}, new={"is_active": obj.is_active})
            messages.success(request, "Customer status updated.")
        return redirect("customers:customer_detail", pk=pk)

    form = DirectoryForm(request.POST if post else None, instance=obj)
    for action, fields in policy.EXTRA.items():
        # Omitted groups must never reset discounts or unchecked verification flags.
        if not pk or not (fields.intersection(request.POST) if post else can(action)):
            for name in fields:
                form.fields.pop(name)
    if post and set(request.POST) - META - set(form.fields):
        raise PermissionDenied
    if post and form.is_valid():
        saved = form.save()
        audit.record(audit.Action.UPDATE if pk else audit.Action.CREATE, "customers", request=request,
                     instance=saved, new={"fields": form.changed_data}, message="Customer details saved.")
        messages.success(request, "Customer saved.")
        return redirect("customers:customer_detail", pk=saved.pk)
    return render(request, "customers/workspace.html", dict(ctx, form=form))
