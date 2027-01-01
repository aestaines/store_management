from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.audit_logs import services as audit
from apps.core.crud import apply_search, model_form_view, render_list
from apps.core.decorators import access_any, access_required
from apps.core.scope import scope_store
from apps.core.tables import Column, choice_filter
from apps.stores.selectors import get_active_store

from .forms import CUSTOMER_FIELDS, CustomerForm
from .models import Customer

MANAGE = "accounts.manage_customers"


def customer_store(user):
    store = get_active_store(user)
    if store is None:
        raise PermissionDenied
    return store


def customers_for(user):
    return Customer.objects.filter(business_entity_id=customer_store(user).business_entity_id)


@access_required(MANAGE)
def customer_list(request):
    qs = apply_search(customers_for(request.user), request.GET.get("q"), ["name", "phone", "email"])
    status = request.GET.get("status")
    if status in ("active", "inactive"):
        qs = qs.filter(is_active=(status == "active"))
    return render_list(
        request, qs, title="Customers", icon="fa-address-book", search_placeholder="Search name, phone or email",
        create_url=reverse("customers:customer_create"), create_label="Add customer",
        filters=[choice_filter(request, "status", "Any status", [("active", "Active"), ("inactive", "Inactive")])],
        columns=[Column("Name", "name", "link", link="customers:customer_detail"), Column("Phone", "phone"),
                 Column("Email", "email"), Column("Discount %", "discount_percent", "qty", "end"),
                 Column("Points", "loyalty_points", align="end"), Column("Status", "is_active", "bool")],
        actions=[{"label": "View", "url": "customers:customer_detail", "icon": "fa-eye"},
                 {"label": "Edit", "url": "customers:customer_edit", "icon": "fa-pen"},
                 {"label": "Activate / deactivate", "url": "customers:customer_toggle", "icon": "fa-toggle-on", "post": True,
                  "confirm": "Change this customer's active status?"}],
        empty_text="No customers yet. Walk-in customers do not need to be registered.",
    )


@access_required(MANAGE)
def customer_create(request):
    customer = Customer(business_entity_id=customer_store(request.user).business_entity_id)
    return model_form_view(request, CustomerForm, customer, module="customers", fields=CUSTOMER_FIELDS, label="Customer",
                           success_url=lambda c: reverse("customers:customer_detail", args=[c.pk]),
                           title="Add customer", back_url=reverse("customers:customer_list"))


@access_required(MANAGE)
def customer_edit(request, pk):
    customer = get_object_or_404(customers_for(request.user), pk=pk)
    return model_form_view(request, CustomerForm, customer, module="customers", fields=CUSTOMER_FIELDS, label="Customer",
                           success_url=lambda c: reverse("customers:customer_detail", args=[c.pk]),
                           title=f"Edit customer: {customer.name}", back_url=reverse("customers:customer_detail", args=[pk]))


@access_required(MANAGE)
@require_POST
def customer_toggle(request, pk):
    customer = get_object_or_404(customers_for(request.user), pk=pk)
    old = {"is_active": customer.is_active}
    from apps.core.lifecycle import blocked
    if blocked(request, customer):
        return redirect("customers:customer_list")
    customer.is_active = not customer.is_active
    customer.save(update_fields=["is_active", "updated_at"])
    audit.record(audit.Action.UPDATE, "customers", request=request, instance=customer, old=old,
                 new={"is_active": customer.is_active}, message=f"Customer '{customer.name}' status changed")
    messages.success(request, f"'{customer.name}' is now {'active' if customer.is_active else 'inactive'}.")
    return redirect("customers:customer_list")


@access_required(MANAGE)
def customer_detail(request, pk):
    from apps.sales.models import Sale

    customer = get_object_or_404(customers_for(request.user), pk=pk)
    sales = scope_store(Sale.objects.filter(
        customer=customer, store__business_entity_id=customer.business_entity_id,
    ).select_related("cashier"), request.user, "store")
    totals = sales.aggregate(spent=Sum("total"), count=Count("id"))
    return render(request, "customers/customer_detail.html", {
        "customer": customer, "sales": sales[:50], "spent": totals["spent"] or 0, "sale_count": totals["count"],
    })


@access_any("accounts.use_pos", MANAGE)
def api_search(request):
    from apps.core import store_customers
    if store_customers.enabled():
        # The reviewed POS guard handles its own search. Block legacy fallback.
        raise PermissionDenied
    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})
    store = get_active_store(request.user)
    if store is None:
        return JsonResponse({"results": []})
    qs = apply_search(Customer.objects.filter(is_active=True, business_entity_id=store.business_entity_id),
                      q, ["name", "phone", "email"])[:10]
    return JsonResponse({
    "results": [
        {
            "id": c.pk,
            "name": c.name,
            "phone": c.phone,
            "discount": str(c.discount_percent),
            "points": c.loyalty_points,
            "statutory_discount_type": c.statutory_discount_type,
            "statutory_id_verified": c.statutory_id_verified,
        }
        for c in qs
    ]
})
