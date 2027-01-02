from functools import cache

from django.conf import settings
from django.urls import reverse

from .navigation import build_navigation


def workspace_navigation(nav, path):
    """Derive page identity from the same permission-filtered links as the sidebar."""
    section = "Workspace"
    home_url = reverse("stores:business_workspace_home")
    home = next((link for link in nav if link.get("href") == home_url), None)
    if home is None:
        home_url = reverse("dashboard:index")
        home = next((link for link in nav if link.get("href") == home_url), None)
    for link in nav:
        if link["type"] == "section":
            section = link["label"]
        elif link["active"]:
            return {"section": section, "home": home, "module": link,
                    "detail": link["href"] != path}
    return {"section": "Account", "home": home}


def app_context(request):
    if hasattr(request, "_store_entry_context"):
        return request._store_entry_context
    ctx = {"APP_NAME": settings.APP_NAME}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from apps.accounts.personnel_middleware import is_restricted_personnel
        from apps.stores.models import BusinessEntity
        from apps.stores.selectors import get_active_store

        ctx["restricted_workspace"] = cache(lambda: is_restricted_personnel(user))
        from apps.customers.portal_policy import buyer_allowed
        ctx["customer_portal_available"] = buyer_allowed(user)
        ctx["commerce_portal_available"] = settings.ERP_COMMERCE_ENABLED and ctx["customer_portal_available"]

        match = getattr(request, "resolver_match", None)
        current = ""
        if match and match.url_name:
            current = f"{match.namespace}:{match.url_name}" if match.namespace else match.url_name
        if ctx["commerce_portal_available"] and current.startswith("customer_portal:"):
            from apps.commerce.services import buyer_notices
            ctx["buyer_unread_orders"] = cache(lambda: buyer_notices(user).filter(read_at__isnull=True).count())
        from .notices import unread, preview
        from apps.stores.workspace import selection_choices, current as workspace_branch
        from apps.stores.business_workspace_entry import applies_to
        ctx["business_workspace_enabled"] = applies_to(user)
        ctx["branch_choices"] = cache(lambda: selection_choices(request).exists())
        ctx["workspace_branch"] = workspace_branch(request)
        from .inventory_overview_pilot import enabled as inventory_pilot_enabled
        ctx["inventory_overview_pilot_enabled"] = inventory_pilot_enabled()
        from apps.catalog.secure_products import enabled as catalog_enabled
        ctx["catalog_products_pilot_enabled"] = catalog_enabled()
        ctx["operational_pilot_enabled"] = ctx["inventory_overview_pilot_enabled"] or ctx["catalog_products_pilot_enabled"]
        operational_workspace = None
        if (ctx["operational_pilot_enabled"] or ctx["business_workspace_enabled"]) and not user.is_superuser:
            from apps.stores.business_workspace_session import current_workspace
            from apps.stores.models import Store
            operational_workspace = current_workspace(user, request.session)
            if operational_workspace and ctx["business_workspace_enabled"]:
                ctx["branch_switch_revision"] = operational_workspace.revision
                ctx["workspace_business"] = BusinessEntity.objects.filter(
                    pk=operational_workspace.business_id, is_active=True,
                ).first()
            if operational_workspace and operational_workspace.branch_id:
                ctx["strict_workspace_branch"] = Store.objects.filter(
                    pk=operational_workspace.branch_id,
                    business_entity_id=operational_workspace.business_id,
                    is_active=True,
                ).first()
                if current == "inventory:overview" or (catalog_enabled() and current.startswith("catalog:")):
                    ctx["workspace_branch"] = ctx["strict_workspace_branch"]
        # The header must not present a setup/default branch as an explicitly
        # selected operational workspace. Keep the legacy setup state separate.
        ctx["workspace_indicator"] = (
            ctx.get("strict_workspace_branch")
            if (ctx["operational_pilot_enabled"] or ctx["business_workspace_enabled"]) and not user.is_superuser
            else ctx["workspace_branch"]
        )
        from .collaboration import communication_shortcuts
        mailbox = match.kwargs.get("business_id") if current == "core:messages" else None
        if ctx["business_workspace_enabled"]:
            mailbox = operational_workspace.business_id if operational_workspace else None
        ctx["communication_shortcuts"] = cache(
            lambda: {} if ctx["business_workspace_enabled"] and not mailbox else
            communication_shortcuts(user, ctx["workspace_branch"], mailbox)
        )
        ctx["notice_preview"] = cache(lambda: preview(user))
        if user.is_superuser:
            from .models import RegistrationRequest
            ctx["pending_requests"] = cache(lambda: RegistrationRequest.objects.filter(status="new").count())
        ctx["unread_notifications"] = cache(lambda: unread(user))
        branch_links = []
        state = getattr(request, "personnel_state", None)
        if state:
            ctx["employment"] = state
            selected = request.GET.get("branch") if current in ("accounts:branch_records", "accounts:my_permissions", "accounts:staff_expense", "accounts:staff_expense_edit", "accounts:staff_stock", "accounts:staff_order") else None
            navigation_state = state
            if selected and selected != str(state["branch"].pk):
                from apps.accounts.operational_access import resolve
                from apps.accounts.personnel_middleware import validated_personnel_membership
                from apps.accounts.branch_permissions import branches_for
                member = validated_personnel_membership(user)
                branch = next((b for b in branches_for(member) if str(b.pk) == selected), None)
                navigation_state = resolve(member, branch) if branch else {"reads": {}}
            from .reviewed_branch_reads import reviewed_branch_reads
            reviewed = reviewed_branch_reads()
            for module, label in navigation_state["reads"].items():
                # Never present an alternative legacy page when the canonical
                # reviewed route is unavailable, denied, or lacks a workspace.
                if module in reviewed:
                    continue
                href = reverse("accounts:branch_records", args=[module])
                branch_links.append(dict(type="link", label=label, icon="fa-list", module_key=f"aes.retail.{module}",
                    href=f"{href}?branch={navigation_state['branch'].pk}", active=request.path == href))
        ctx["nav"] = build_navigation(user, current, capabilities=getattr(request, "operational_access", ()),
                                      branch_links=branch_links, workspace_branch=ctx["workspace_branch"],
                                      operational_workspace=operational_workspace)
        if ctx["business_workspace_enabled"]:
            # Opt-in navigation advertises only reviewed operational pages.
            # Existing administration routes retain their own tenant checks;
            # this is not a blanket retrofit of legacy operational routes.
            allowed = set()
            if not getattr(request, "business_only_personnel", False):
                allowed.add(reverse("core:help_center"))
                if ctx.get("workspace_business"):
                    allowed.update(reverse(name) for name in (
                        "core:communications", "organization:index",
                        "accounts:business_user_list", "core:my_subscription", "stores:settings",
                    ))
                    if ctx.get("strict_workspace_branch"):
                        if inventory_pilot_enabled():
                            allowed.add(reverse("inventory:overview"))
                            from . import store_inventory
                            if store_inventory.enabled():
                                allowed.update(reverse(name) for name in store_inventory.TOOLS)
                        from . import store_pos
                        if store_pos.ready():
                            allowed.add(reverse("sales:pos"))
                        from . import store_sales, store_purchasing
                        from . import store_customers, store_expenses, store_treasury, store_obligations, store_commerce
                        from . import store_promotions, store_reports
                        if store_reports.enabled():
                            allowed.add(reverse("reports:index"))
                        if store_promotions.enabled():
                            allowed.update(reverse(name) for name in store_promotions.TOOLS)
                        if store_commerce.enabled():
                            allowed.update(reverse(name) for name in (*store_commerce.TOOLS, "commerce:preparation", "commerce:delivery"))
                        if store_obligations.enabled():
                            allowed.update(reverse(name) for name in store_obligations.TOOLS)
                        if store_treasury.enabled():
                            allowed.update(reverse(name) for name in store_treasury.TOOLS)
                        if store_expenses.enabled():
                            allowed.update(reverse(name) for name in store_expenses.TOOLS)
                        if store_customers.enabled():
                            allowed.update(reverse(name) for name in store_customers.TOOLS)
                        if store_purchasing.enabled():
                            allowed.update(reverse(name) for name in store_purchasing.TOOLS)
                        if store_sales.enabled():
                            allowed.update(reverse(name) for name in store_sales.TOOLS)
                        if catalog_enabled():
                            allowed.add(reverse("catalog:product_list"))
                            from . import catalog_config
                            if catalog_config.enabled():
                                allowed.update(reverse(name) for name in catalog_config.TOOLS)
                        from .page_pilot_policy import pilot_enabled_for
                        if pilot_enabled_for(user, "dashboard:index"):
                            allowed.add(reverse("dashboard:index"))
            filtered = []
            section = None
            for link in ctx["nav"]:
                if link["type"] == "section":
                    section = link
                elif link.get("href") in allowed:
                    if section is not None:
                        filtered.append(section)
                        section = None
                    filtered.append(link)
            ctx["nav"] = filtered
            home_url = reverse("stores:business_workspace_home")
            ctx["nav"].insert(0, {
                "type": "link", "label": "Business workspace", "icon": "fa-building",
                "href": home_url, "active": current.startswith("stores:business_workspace_"),
            })
        if (getattr(request, "business_only_personnel", False)
                or (ctx["business_workspace_enabled"] and not ctx.get("workspace_business"))):
            ctx["communication_shortcuts"] = {}
        if ctx["business_workspace_enabled"] and ctx.get("workspace_business"):
            from .application_launcher import STORE_HOME, application_navigation, business_launcher
            if (current in ("core:help_center", "stores:business_workspace_home", STORE_HOME, "inventory:overview", "dashboard:index")
                    or current.startswith(("catalog:", "inventory:", "sales:", "suppliers:", "purchases:", "customers:"))) and not getattr(request, "business_only_personnel", False):
                ctx["launcher"] = business_launcher(user, ctx)
            business = ctx.get("workspace_business")
            if (current == "stores:settings" and business and business.primary_owner_id == user.pk
                    and not getattr(request, "business_only_personnel", False)):
                from apps.sales.workspace_invoice import access_status
                ctx["invoice_visible"], ctx["invoice_status"] = access_status(user, operational_workspace)
                ctx["approval_visible"] = any(link.get("href") == reverse("sales:approvals") for link in ctx["nav"])
            application_navigation(ctx, current)
        if current == "core:help_center":
            ctx["help_workspace"] = operational_workspace
        ctx["workspace"] = workspace_navigation(ctx["nav"], request.path)
        ctx["workspace"]["page"] = current.split(":")[-1].replace("_", " ").capitalize()

        from .help_registry import contextual_links
        contextual_links(ctx, current, request.path)

        # Resolve only when the profile or a group-less user's header needs it.
        from apps.accounts.role_display import business_roles_by_user

        @cache
        def my_business_roles():
            return business_roles_by_user([user.pk])[user.pk]

        ctx["my_business_roles"] = my_business_roles
        store = getattr(request, "pos_store", None) or get_active_store(user)
        if catalog_enabled() and current.startswith("catalog:"):
            store = ctx.get("strict_workspace_branch")
        ctx["active_store"] = store
        ctx["legacy_store"] = cache(lambda: store if store and not BusinessEntity.objects.exists() else None)
        ctx["CURRENCY"] = store.currency_symbol if store else "₱"
    return ctx
