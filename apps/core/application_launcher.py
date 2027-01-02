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
            elif (browse and status.reason == "setup" and getattr(status, "missing", ()) == ("branch",)
                  and key in {"aes.retail.inventory", "aes.retail.catalog"}):
                cards["store_needs_branch"] = True
            elif browse and status.reason == "outside_plan" and key in {"aes.retail.inventory", "aes.retail.catalog", "aes.commerce.orders", "aes.commerce.delivery"}:
                cards["locked"].append(card)
    cards["business_links"] = [card for card in cards["available"] if card["workspace_key"] != "inventory"]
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
    from . import store_treasury, store_obligations, store_commerce
    if store_commerce.enabled():
        routes.update(("commerce:queue", "commerce:delivery", "commerce:preparation"))
    if store_obligations.enabled():
        routes.add("obligations:payables")
    if store_treasury.enabled():
        routes.add("treasury:index")
    if browse:
        routes.update({"organization:index", "accounts:business_user_list", "stores:settings"})
    branch = ctx.get("strict_workspace_branch")
    if ctx["inventory_overview_pilot_enabled"]:
        routes.add("inventory:overview")
    if ctx["catalog_products_pilot_enabled"]:
        routes.add("catalog:product_list")
    reviewed = {key: item for key, item in catalog.items() if item["route"] in routes}
    # Receivables-only personnel can launch the same module from their authorized entry.
    key = "aes.platform.obligations"
    if (key in reviewed and reverse("obligations:payables") not in visible
            and reverse("obligations:receivables") in visible):
        reviewed[key] = dict(reviewed[key], route="obligations:receivables")

    # Kitchen-only personnel may launch Commerce directly into preparation.
    key = "aes.commerce.orders"
    if (key in reviewed and reverse("commerce:queue") not in visible
            and reverse("commerce:preparation") in visible):
        reviewed[key] = dict(reviewed[key], route="commerce:preparation")

    def status_for(key):
        return module_status(business_id=business.pk, key=key, branch_id=branch.pk if branch else None,
                             operator_id=user.pk, snapshot=snapshot)

    cards = launcher_cards(applications=sorted(APPLICATIONS, key=lambda app: (app.order, app.key)),
                           visible=visible, reviewed=reviewed, browse=browse, status_for=status_for)
    # A subscribed primary owner must not be left with a silently missing commerce app.
    # No link is created here: the authorization-filtered menu remains the only source.
    if (business.primary_owner_id == user.pk
            and store_commerce.COMMERCE in {module.pk for module in snapshot[1]}
            and reverse("commerce:queue") not in visible):
        cards["commerce_setup_issue"] = (store_commerce.owner_setup_issue(business, branch, snapshot=snapshot)
                                         or "Re-select this business and branch, then refresh the workspace.")
        cards["locked"] = [card for card in cards["locked"] if card["workspace_key"] != "ecommerce"]
    if cards["locked"] and business.primary_owner_id == user.pk and reverse("core:my_subscription") in visible:
        cards["subscription_url"] = reverse("core:my_subscription")
    return cards


STORE_HOME = "stores:store_management"


def application_navigation(ctx, current):
    """Split the already filtered business menu without creating module grants."""
    from .store_sales import TOOLS as sales
    from . import store_pos, store_purchasing
    from . import store_customers, store_expenses, store_promotions
    from . import store_reports
    reports = store_reports.TOOLS if store_reports.enabled() else {}
    promotions = store_promotions.TOOLS if store_promotions.enabled() else {}
    expenses = store_expenses.TOOLS if store_expenses.enabled() else {}
    from . import catalog_config
    config = catalog_config.TOOLS if catalog_config.enabled() else {}
    customers = store_customers.TOOLS if store_customers.enabled() else {}
    purchasing = store_purchasing.TOOLS if store_purchasing.enabled() else {}
    SALES_TOOLS = ({"sales:pos": "Open the terminal for walk-in sales.", **sales}
                   if store_pos.ready() else sales)
    from .store_inventory import TOOLS
    routes = ("dashboard:index", "catalog:product_list", "inventory:overview", *TOOLS, *SALES_TOOLS, *customers, *purchasing, *config, *expenses, *promotions, *reports)
    urls = [reverse(route) for route in routes]
    menu = ctx["nav"]
    visible = {item["href"]: item for item in menu if item["type"] == "link"}
    launcher = ctx.get("launcher", {})
    ready = {card["href"] for card in launcher.get("available", ())}
    # Dashboard has its own reviewed page policy in build_navigation.
    ready.add(urls[0])
    links = [visible[url] for url in urls[:3] if url in visible and url in ready]
    # Additional pages pass their own combined authorization in build_navigation.
    # An operator can have movements access without an overview grant.
    links.extend(dict(visible[reverse(route)], description=description)
                 for route, description in {**config, **TOOLS, **SALES_TOOLS, **customers, **purchasing, **expenses, **promotions, **reports}.items() if reverse(route) in visible)
    groups = []
    for label, paths in (("Overview", urls[:1]), ("Catalog", urls[1:2] + [reverse(r) for r in config]), ("Inventory", urls[2:3 + len(TOOLS)]),
                         ("Sales", [reverse(r) for r in (*SALES_TOOLS, *customers)
                                    if r not in {"sales:approvals", "sales:invoice_series_list"}]),
                         ("Invoice Management", [reverse("sales:approvals"), reverse("sales:invoice_series_list")]),
                         ("Purchasing", [reverse(r) for r in purchasing]),
                         ("Promotions", [reverse(r) for r in promotions]),
                         ("Expenses", [reverse(r) for r in expenses]),
                         ("Reports", [reverse(r) for r in reports])):
        entries = [link for link in links if link["href"] in paths]
        if entries:
            groups.append({"label": label, "links": entries})
    ctx["store_groups"] = groups
    ctx["store_links"] = links
    ctx["store_dashboard_available"] = any(link["href"] == urls[0] for link in links)
    store_page = current == STORE_HOME or current in routes or current.startswith(("catalog:", "inventory:", "sales:", "suppliers:", "purchases:", "customers:", "expenses:", "promotions:", "reports:"))
    home = dict(menu[0], label="All Applications", icon="fa-grip")
    if store_page:
        ctx["nav"] = [home]
        if links:
            ctx["nav"].extend([
                {"type": "link", "label": "Store Management", "icon": "fa-store",
                 "href": reverse(STORE_HOME), "active": current == STORE_HOME},
            ])
            help_url = reverse("core:help_center")
            if help_url in visible:
                ctx["nav"].append(visible[help_url])
            for group in groups:
                ctx["nav"].append({"type": "section", "label": group["label"]})
                ctx["nav"].extend(group["links"])
        return

    # On business pages keep administration, collaboration and help together.
    filtered = [home]
    section = None
    for item in menu[1:]:
        if item["type"] == "section":
            section = item
        elif item["href"] not in urls:
            if section:
                filtered.append(section)
                section = None
            filtered.append(item)
    ctx["nav"] = filtered
