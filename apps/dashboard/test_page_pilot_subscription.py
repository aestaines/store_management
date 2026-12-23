from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.core.models import BusinessSubscription, SubscriptionPlan, RegisteredModule, RegisteredPage, PageRoute
from apps.core.registry import synchronize
from apps.core.page_navigation import build_page_navigation
from apps.stores.models import Store
from apps.stores.workspace import KEY


@override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
class DashboardSubscriptionTests(TestCase):
    def test_real_subscription_lifecycle(self):
        synchronize(dry_run=False)
        module = RegisteredModule.objects.get(pk="aes.platform.dashboard")
        module.enabled = True
        module.save(update_fields=["enabled"])
        owner = User.objects.create_user(username="subscription-owner")
        business = create_business_entity(owner=owner, code="SUBPILOT", registered_name="Subscription pilot")
        branch = Store.objects.create(name="Main", code="SUBMAIN", business_entity=business)
        page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)
        PageRoute.objects.create(page=page, route_name="dashboard:index")
        self.client.force_login(owner)
        session = self.client.session
        session[KEY] = branch.pk
        session.save()

        def check(allowed):
            nav = build_page_navigation(actor=owner, branch=branch, reviewed_routes=("dashboard:index",))
            self.assertEqual(bool(nav), allowed)
            self.assertEqual(self.client.get(reverse("dashboard:index")).status_code, 200 if allowed else 403)

        BusinessSubscription.objects.filter(business=business).delete()
        check(False)
        plan = SubscriptionPlan.objects.create(code="pilot-test", version=1)
        now = timezone.now()
        subscription = BusinessSubscription.objects.create(business=business, plan=plan, starts_at=now-timedelta(days=2))
        check(False)
        plan.modules.add(module)
        check(True)
        subscription.suspended_modules.add(module)
        check(False)
        subscription.suspended_modules.clear()
        check(True)
        subscription.ends_at = now-timedelta(days=1)
        subscription.save(update_fields=["ends_at"])
        check(False)
        subscription.ends_at = None
        subscription.save(update_fields=["ends_at"])
        check(True)
        subscription.is_active = False
        subscription.save(update_fields=["is_active"])
        check(False)
