from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit_logs.models import AuditLog
from apps.core.entitlements import deployment_catalog
from apps.core.models import BusinessSubscription, RegisteredModule, SubscriptionPlan
from apps.core.navigation import build_navigation
from apps.core.registry import PLUGINS, synchronize, validate
from apps.stores.models import BusinessEntity


class ModuleAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin", "admin@example.test", "test")
        cls.staff = User.objects.create_user("staff", "staff@example.test", is_staff=True)
        cls.index = reverse("core:modules")
        cls.refresh = reverse("core:module_refresh")
        cls.plans = reverse("core:subscription_publish")
        cls.pos = "aes.retail.pos"
        cls.catalog = "aes.retail.catalog"
        synchronize(dry_run=False)

    def setUp(self):
        self.client.force_login(self.admin)

    def url(self, key):
        return reverse("core:module_configure", args=[key])

    def submit(self, key, enabled=False, **fields):
        url = self.url(key)
        data = dict(token=self.client.get(url).context["token"], reason="Deployment review",
                    availability="enabled" if enabled else "disabled", confirm="yes", sort_order=0)
        data.update(fields)
        return self.client.post(url, data)

    def test_workspace_labels_and_platform_help(self):
        page = self.client.get(self.index, {"q": "Store Management"})
        self.assertContains(page, "Retail &amp; POS")
        self.assertContains(page, "Website listings")
        self.assertContains(page, "/core/help/?app=platform")
        help_page = self.client.get(reverse("core:help_center"), {"app": "platform"})
        self.assertContains(help_page, "Does publishing an application enable it")
        self.assertNotContains(help_page, "How do I start a shift?")

    def test_only_superadministrator_can_read_or_write(self):
        self.client.force_login(self.staff)
        for url in (self.index, self.url(self.pos)):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(self.refresh).status_code, 403)
        self.assertEqual(self.client.post(self.url(self.pos)).status_code, 403)
        self.assertNotIn(self.index, [item.get("href") for item in build_navigation(self.staff, "")])
        self.assertEqual(RegisteredModule.objects.filter(enabled=False).count(), 0)

    def test_sync_requires_review_and_new_modules_appear_in_plan(self):
        RegisteredModule.objects.get(pk=self.pos).delete()
        page = self.client.get(self.index)
        self.assertContains(page, "Synchronize registry")
        self.assertEqual(self.client.get(self.refresh).status_code, 405)
        self.client.post(self.refresh, {"confirm": "yes", "token": "invalid"})
        self.assertNotIn(self.pos, deployment_catalog())
        self.assertRedirects(self.client.post(self.refresh, {"confirm": "yes", "token": page.context["token"]}), self.index)
        self.assertContains(self.client.get(self.plans), self.pos)
        self.assertNotContains(self.client.get(self.plans), "aes.platform.users")
        expected = {key for key, item in validate(PLUGINS).items()
                    if item["deployable"] and key != "aes.platform.users"}
        self.assertEqual(self.client.get(self.index).context["ready"], len(expected))
        self.assertEqual(set(deployment_catalog()), expected)
        for key in ("aes.platform.treasury", "aes.platform.obligations", "aes.commerce.orders"):
            self.assertContains(self.client.get(self.plans), key)

    def test_disable_survives_sync_and_blocks_direct_requests(self):
        self.assertContains(self.submit(self.pos, confirm=""), "Confirm the platform-wide")
        self.assertEqual(self.submit(self.pos).status_code, 302)
        synchronize(dry_run=False)
        self.assertNotContains(self.client.get(self.plans), self.pos)
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 403)
        self.assertEqual(self.client.post(reverse("sales:api_checkout")).status_code, 403)
        self.assertNotIn(reverse("sales:pos"), [i.get("href") for i in build_navigation(self.admin, "")])
        self.assertTrue(AuditLog.objects.filter(user=self.admin, message="Deployment review").exists())
        self.assertEqual(self.submit(self.pos, True).status_code, 302)
        self.assertContains(self.client.get(self.plans), self.pos)

    def test_dependencies_platform_protection_and_stale_changes(self):
        self.assertContains(self.submit(self.catalog), "Required by")
        self.assertIn(self.catalog, deployment_catalog())
        self.submit("aes.platform.help")
        self.assertIn("aes.platform.help", deployment_catalog())
        old = self.client.get(self.url(self.pos)).context["token"]
        self.submit(self.pos, True, sidebar_group="Counters", label_override="Till", sort_order=5)
        self.assertContains(self.submit(self.pos, token=old), "usage changed")
        self.assertIn(self.pos, deployment_catalog())
        labels = [link["label"] for link in build_navigation(self.admin, "sales:pos")]
        self.assertIn("Counters", labels)
        self.assertGreater(labels.index("Till"), labels.index("Counters"))
        self.assertNotIn("Till", [link["label"] for link in build_navigation(self.staff, "")])
        self.assertEqual(self.submit(self.pos).status_code, 302)
        # Commerce is another installed dependent of Sales. Its protection
        # must not be bypassed by disabling POS first.
        self.assertContains(self.submit("aes.retail.sales"), "Required by E-commerce &amp; Online Ordering")
        self.assertIn("aes.retail.sales", deployment_catalog())
        # Simulate a deployment where the Commerce plugin is not available;
        # Sales can then be disabled and POS cannot be re-enabled.
        RegisteredModule.objects.filter(pk="aes.commerce.orders").update(available=False)
        self.assertEqual(self.submit("aes.retail.sales").status_code, 302)
        self.assertContains(self.submit(self.pos, True), "enable its dependencies first")
        self.assertNotIn(self.pos, deployment_catalog())

    def test_plan_usage_suspension_and_filters(self):
        plan = SubscriptionPlan.objects.create(code="platinum", version=1)
        plan.modules.set(deployment_catalog().keys())
        business = BusinessEntity.objects.create(code="ABC", registered_name="Harbor Market")
        sub = BusinessSubscription.objects.create(business=business, plan=plan,
            starts_at=timezone.now() - timedelta(days=1))
        sub.suspended_modules.add("aes.retail.inventory")
        page = self.client.get(self.url(self.pos))
        for text in ("Harbor Market", "Platinum v1", "Module suspended", "Resume own held sales"):
            self.assertContains(page, text)
        self.assertContains(self.submit(self.pos), "Included in a plan revision")
        self.assertIn(self.pos, deployment_catalog())
        page = self.client.get(self.index, {"state": "Ready", "q": "pos terminal"})
        self.assertEqual([row.pk for row in page.context["page_obj"]], [self.pos])
        self.assertEqual(page.context["page_obj"][0].live_count, 1)
