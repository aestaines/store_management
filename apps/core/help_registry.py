"""Discover installed guides and filter answers before sending HTML to the browser."""
from functools import cache
from importlib import import_module

from django.apps import apps
from django.urls import reverse
from django.utils.module_loading import module_has_submodule

from .application_registry import APPLICATIONS
from .entitlements import module_status, subscription_snapshot
from .module_navigation import module_key


def chapter(key, title, description, *entries):
    return dict(id=key, title=title, description=description,
                faqs=[dict(question=q, answer=a, routes=routes.split()) for routes, q, a in entries])


def contextual_links(ctx, current, path):
    """Preserve the original navigation decision. A link only selects a topic filter."""
    if current == "core:help_center":
        return
    url = reverse("core:help_center")
    nav = ctx["nav"]
    item = next((link for link in nav if link.get("href") == url), None)
    if not item:
        return
    if current.startswith(("catalog:", "inventory:", "sales:", "purchases:", "suppliers:",
                           "customers:", "expenses:", "reports:", "promotions:")) or current in (
                               "stores:store_management", "dashboard:index") and ctx.get("store_links"):
        key = "store"
    elif current.startswith("organization:") or current in ("accounts:business_user_list", "stores:settings"):
        key = "business_admin"
    elif current in ("core:communications", "core:messages"):
        key = "collaboration"
    elif current in ("core:my_subscription", "core:compare_plans"):
        key = "subscription"
    elif current.startswith("core:") and path.startswith((reverse("core:modules"), reverse("core:subscriptions"))):
        key = "platform"
    else:
        module = module_key(current)
        key = next((app.key for app in APPLICATIONS
                    if app.status == "development" and module in app.modules), None)
    if key:
        item["href"] = f"{url}?app={key}"


@cache
def guides():
    # An installed app may contribute help_topics.HELP_TOPICS under its registered key.
    groups = {"general": "General ERP", "store": "Store Management", "subscription": "My Subscription", "platform": "Platform setup"}
    groups.update({app.key: app.label for app in APPLICATIONS if app.status == "development"})
    chapters = {key: [] for key in groups}
    ids = set()
    for config in apps.get_app_configs():
        if not module_has_submodule(config.module, "help_topics"):
            continue
        provider = import_module(f"{config.name}.help_topics")
        for key, sections in provider.HELP_TOPICS.items():
            if key not in chapters:
                continue
            for section in sections:
                if section["id"] in ids:
                    raise ValueError(f'Duplicate help topic {section["id"]}')
                ids.add(section["id"])
                chapters[key].append(section)
    return [(key, groups[key], sections) for key, sections in chapters.items() if sections]


def help_context(request, ctx):
    from . import store_inventory, store_purchasing, store_reports
    from apps.catalog.secure_products import station_visible

    visible = {link["href"] for link in [*ctx["nav"], *ctx.get("store_links", ())]
               if link.get("type") == "link"}
    scope = ctx.get("help_workspace")
    business_mode = ctx["business_workspace_enabled"]
    user = request.user

    @cache
    def snapshot():
        return subscription_snapshot(scope.business_id)

    @cache
    def entitled(key):
        return bool(key and scope and module_status(business_id=scope.business_id, key=key,
            branch_id=scope.branch_id, operator_id=user.pk, snapshot=snapshot()).ready)

    @cache
    def allowed(route):
        if route in {"core:modules", "core:subscriptions"}:
            return user.is_superuser
        if route == "core:my_subscription":
            from .billing import _workspace_owned
            return not user.is_superuser and _workspace_owned(request).exists()
        if route in {"purchases:order_create", "purchases:order_approve", "purchases:order_receive",
                     "purchases:return_create", "purchases:record_payment"}:
            action = "purchases:payment_create" if route == "purchases:record_payment" else route
            return bool(business_mode and entitled("aes.retail.purchases")
                        and store_purchasing.visible(user, scope, action, "POST"))
        if route in {"inventory:request_loss", "inventory:approve_loss"}:
            action = "request" if route == "inventory:request_loss" else "approve"
            return business_mode and allowed("inventory:adjust") and store_inventory.adjustment_allowed(user, scope, action)
        if route == "catalog:product_edit":
            from apps.catalog.secure_products import product_edit_visible
            return business_mode and allowed("catalog:product_list") and product_edit_visible(request, scope)
        if route == "catalog:weighing":
            return bool(business_mode and scope and scope.branch_id and allowed("catalog:product_list")
                        and station_visible(user, scope))
        if route == "reports:profit-and-loss":
            return (allowed("reports:index") and
                    (store_reports.PROFIT in store_reports.available(user, scope) if business_mode else
                     user.has_perm("accounts.view_financial_reports") and user.has_perm("accounts.view_cost_price")))
        return reverse(route) in visible and (not business_mode or entitled(module_key(route)))

    sections, filters = [], []
    for key, label, chapters in guides():
        if user.is_superuser and key not in {"general", "platform"}:
            continue
        count = 0
        for chapter in chapters:
            rows = [faq for faq in chapter["faqs"] if key == "general" or
                    any(allowed(route) for route in faq.get("routes", chapter.get("routes", ())))]
            if rows:
                sections.append(dict(chapter, faqs=rows, app=key, application=label))
                count += len(rows)
        if count:
            filters.append(dict(key=key, label=label, count=count))
    selected = request.GET.get("app")
    return dict(sections=sections, help_apps=filters,
                selected_app=selected if any(f["key"] == selected for f in filters) else "")
