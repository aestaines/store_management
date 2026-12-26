"""Business home presentation. Only reuse links from the filtered workspace menu."""
from django.urls import reverse

from .application_registry import APPLICATIONS


def launcher_cards(*, applications, visible, reviewed, browse, status_for):
    """Keep module access independent even when several share a workspace."""
    cards = {"available": [], "locked": [], "upcoming": []}
    for app in applications:
        if app.status == "planned":
            if browse:
                cards["upcoming"].append(app)
            continue
        if app.status != "development":
            continue
        for key in app.modules:
            module = reviewed.get(key)
            if not module or module["status"] != "released":
                continue
            href = reverse(module["route"])
            if href not in visible and not browse:
                continue
            status = status_for(key)
            card = {"workspace_key": app.key, "label": module["label"], "icon": app.icon, "workspace": app.label}
            if status.ready and href in visible:
                cards["available"].append(dict(card, href=href))
            elif browse and status.reason == "outside_plan" and key in {"aes.retail.inventory", "aes.retail.catalog"}:
                cards["locked"].append(card)
    return cards


def business_launcher(user, ctx):
    from apps.accounts.business_access import can_administer_business_entity
    from .entitlements import module_status, subscription_snapshot

    business = ctx["workspace_business"]
    browse = can_administer_business_entity(user, business)
    visible = {link["href"] for link in ctx["nav"] if link["type"] == "link"}
    snapshot = subscription_snapshot(business.pk)
    catalog = snapshot[3]
    routes = {"core:communications"}
    if browse:
        routes.update({"organization:index", "accounts:business_user_list", "stores:settings"})
    branch = ctx.get("strict_workspace_branch")
    if ctx["inventory_overview_pilot_enabled"]:
        routes.add("inventory:overview")
    if ctx["catalog_products_pilot_enabled"]:
        routes.add("catalog:product_list")
    reviewed = {key: item for key, item in catalog.items() if item["route"] in routes}

    def status_for(key):
        return module_status(business_id=business.pk, key=key, branch_id=branch.pk if branch else None,
                             operator_id=user.pk, snapshot=snapshot)

    cards = launcher_cards(applications=sorted(APPLICATIONS, key=lambda app: (app.order, app.key)),
                           visible=visible, reviewed=reviewed, browse=browse, status_for=status_for)
    if cards["locked"] and business.primary_owner_id == user.pk and reverse("core:my_subscription") in visible:
        cards["subscription_url"] = reverse("core:my_subscription")
    return cards
