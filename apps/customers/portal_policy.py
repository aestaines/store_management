"""Opt-in local pilot. Buyer access is independent from operational permissions."""
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import connection

from .models import CustomerPortalProfile

BUYER_ROUTES = frozenset({"customer_portal:home", "customer_portal:apply", "customer_portal:branding_image", "customer_portal:credit_apply", "customer_portal:credit_history",
                          "customer_portal:discover", "customer_portal:catalog", "customer_portal:catalog_image", "customer_portal:catalog_product",
                          "customer_portal:connect", "customer_portal:cart", "customer_portal:cart_change",
                          "customer_portal:order_submit", "customer_portal:order_history",
                          "customer_portal:order_detail", "customer_portal:order_cancel", "customer_portal:order_payment_proof",
                          "customer_portal:notifications", "customer_portal:read_notifications",
                          "customer_portal:open_notification"})
ACCOUNT_ROUTES = frozenset({
    "accounts:login", "accounts:logout", "accounts:otp_verify",
    "accounts:profile", "accounts:appearance", "accounts:password_change", "accounts:password_reset",
    "accounts:password_reset_done", "accounts:password_reset_confirm", "accounts:password_reset_complete",
    "accounts:otp_preference", "accounts:otp_disable_start", "accounts:otp_disable_verify",
    "accounts:sessions", "accounts:session_revoke", "accounts:session_revoke_others",
})


def enabled():
    return bool(settings.ERP_CUSTOMER_PORTAL_ENABLED and settings.DEBUG
                and settings.APP_ENV in {"development", "test"} and connection.vendor == "mysql")


def portal_only(user):
    return bool(user.is_authenticated and CustomerPortalProfile.objects.filter(
        user_id=user.pk, portal_only=True).exists())


def buyer_allowed(user):
    return bool(enabled() and user.is_authenticated and user.is_active
                and not user.is_staff and not user.is_superuser)


def available(business):
    from apps.core.entitlements import module_status
    from apps.core import store_customers
    return bool(enabled() and store_customers.enabled() and business.is_active
                and store_customers.synchronized()
                and module_status(business_id=business.pk, key="aes.retail.customers").ready)


def owner_allowed(actor, scope):
    from apps.accounts.business_access import business_administration_role
    from apps.core import store_customers
    return bool(enabled() and actor.is_authenticated and actor.is_active
                and not actor.is_staff and not actor.is_superuser and not portal_only(actor)
                and scope and scope.branch_id
                and business_administration_role(actor, scope.business_id) == "owner"
                and store_customers.visible(actor, scope))


class CustomerPortalBoundaryMiddleware:
    """Fail closed for customer-only accounts even when the portal flag is off."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not portal_only(request.user):
            return None
        name = request.resolver_match.view_name
        if name in BUYER_ROUTES | ACCOUNT_ROUTES:
            return None
        if name in {"home", "dashboard:index", "stores:business_workspace_home"} and request.method == "GET":
            from django.shortcuts import redirect
            return redirect("customer_portal:home")
        raise PermissionDenied("Customer accounts do not have access to internal ERP operations.")
