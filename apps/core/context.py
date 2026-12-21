from functools import cache

from django.conf import settings
from django.urls import reverse

from .navigation import build_navigation


def workspace_navigation(nav, path):
    """Derive page identity from the same permission-filtered links as the sidebar."""
    section = "Workspace"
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
    ctx = {"APP_NAME": settings.APP_NAME}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from apps.accounts.personnel_middleware import is_restricted_personnel
        from apps.stores.models import BusinessEntity
        from apps.stores.selectors import get_active_store

        ctx["restricted_workspace"] = cache(lambda: is_restricted_personnel(user))

        match = getattr(request, "resolver_match", None)
        current = ""
        if match and match.url_name:
            current = f"{match.namespace}:{match.url_name}" if match.namespace else match.url_name
        from .notices import unread, preview
        from apps.stores.workspace import choices, current as workspace_branch
        ctx["branch_choices"] = cache(lambda: choices(user).exists())
        ctx["workspace_branch"] = workspace_branch(request)
        from .collaboration import communication_shortcuts
        mailbox = match.kwargs.get("business_id") if current == "core:messages" else None
        ctx["communication_shortcuts"] = cache(
            lambda: communication_shortcuts(user, ctx["workspace_branch"], mailbox)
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
            for module, label in navigation_state["reads"].items():
                href = reverse("accounts:branch_records", args=[module])
                branch_links.append(dict(type="link", label=label, icon="fa-list", module_key=f"aes.retail.{module}",
                    href=f"{href}?branch={navigation_state['branch'].pk}", active=request.path == href))
        from .effective_permissions import resolve_owner_module
        branch = ctx["workspace_branch"]
        owner_dashboard = bool(branch and resolve_owner_module(
            actor=user, business_id=branch.business_entity_id,
            module_key="aes.platform.dashboard", branch_id=branch.pk,
        ).granted)
        ctx["nav"] = build_navigation(user, current, capabilities=getattr(request, "operational_access", ()),
                                      branch_links=branch_links, owner_dashboard=owner_dashboard)
        ctx["workspace"] = workspace_navigation(ctx["nav"], request.path)
        ctx["workspace"]["page"] = current.split(":")[-1].replace("_", " ").capitalize()

        # Resolve only when the profile or a group-less user's header needs it.
        from apps.accounts.role_display import business_roles_by_user

        @cache
        def my_business_roles():
            return business_roles_by_user([user.pk])[user.pk]

        ctx["my_business_roles"] = my_business_roles
        store = get_active_store(user)
        ctx["active_store"] = store
        ctx["legacy_store"] = cache(lambda: store if store and not BusinessEntity.objects.exists() else None)
        ctx["CURRENCY"] = store.currency_symbol if store else "₱"
    return ctx
