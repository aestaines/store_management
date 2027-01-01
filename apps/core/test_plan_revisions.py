from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.stores.models import BusinessEntity
from .models import BusinessSubscription, SubscriptionPlan
from .registry import synchronize


@override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False)
class PlanRevisionTests(TestCase):
    def setUp(self):
        synchronize(dry_run=False)
        self.admin = User.objects.create(username="plans-admin", email="plans@example.org",
                                         is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)
        self.source = SubscriptionPlan.objects.create(
            code="platinum", version=1, display_name="Retail", price=100, cycle="monthly",
            is_public=True, marketing_label="Popular", display_order=2, is_featured=True)
        self.source.modules.add("aes.retail.catalog")
        self.revise = reverse("core:subscription_revise", args=[self.source.pk])
        self.data = dict(version="2", display_name="Retail", price="100.00", cycle="monthly",
                         modules=["aes.retail.catalog", "aes.retail.customers"])

    def enroll(self):
        business = BusinessEntity.objects.create(code="SHOP", registered_name="Example", business_name="Market")
        return BusinessSubscription.objects.create(business=business, plan=self.source, starts_at=timezone.now())

    def test_revision_is_private_and_does_not_move_subscribers(self):
        sub = self.enroll()
        self.assertContains(self.client.get(reverse("core:subscription_plans")), self.revise)
        detail = reverse("core:subscription_plan_detail", args=[self.source.pk])
        self.assertContains(self.client.get(detail), "Market")
        form = self.client.get(self.revise).context["form"]
        self.assertEqual(form["version"].value(), 2)
        self.assertEqual(form["modules"].value(), ["aes.retail.catalog"])
        self.assertEqual(form["cycle"].value(), "monthly")
        review = self.client.post(self.revise, self.data)
        self.assertIn("Customers", review.context["gained"])
        self.assertFalse(review.context["lost"])
        payload = dict(self.data, confirm=review.context["token"])
        self.assertEqual(self.client.post(self.revise, payload).status_code, 302)
        copy = SubscriptionPlan.objects.get(code="platinum", version=2)
        self.assertFalse(copy.is_public)
        self.assertEqual(copy.marketing_label, "Popular")
        self.assertEqual(copy.price, 100)
        self.assertTrue(copy.modules.filter(pk="aes.retail.customers").exists())
        sub.refresh_from_db()
        self.assertEqual(sub.plan_id, self.source.pk)
        self.assertFalse(self.source.modules.filter(pk="aes.retail.customers").exists())
        self.assertEqual(self.client.post(self.revise, payload).status_code, 200)
        self.assertEqual(self.client.get(self.revise).context["form"]["version"].value(), 3)

    def test_source_change_invalidates_confirmation(self):
        review = self.client.post(self.revise, self.data)
        self.source.description = "Updated terms"
        self.source.save()
        response = self.client.post(self.revise, dict(self.data, confirm=review.context["token"]))
        self.assertContains(response, "review expired or changed")
        self.assertFalse(SubscriptionPlan.objects.filter(code="platinum", version=2).exists())

    def test_duplicate_needs_unused_code_and_starts_at_one(self):
        url = reverse("core:subscription_duplicate", args=[self.source.pk])
        self.assertContains(self.client.post(url, dict(self.data, code="platinum")), "Choose a new plan code")
        data = dict(self.data, code="retail-copy")
        review = self.client.post(url, data)
        self.assertEqual(self.client.post(url, dict(data, confirm=review.context["token"])).status_code, 302)
        self.assertTrue(SubscriptionPlan.objects.filter(code="retail-copy", version=1, is_public=False).exists())

    def test_archive_requires_hidden_unassigned_plan(self):
        url = reverse("core:subscription_availability", args=[self.source.pk])
        def change(operation, expected):
            self.assertEqual(self.client.post(url, {"operation": operation}).status_code, 302)
            self.source.refresh_from_db()
            self.assertEqual(self.source.is_active, expected)
        change("archive", True)
        self.source.is_public = False
        self.source.save()
        change("archive", False)
        change("restore", True)
        self.enroll()
        change("archive", True)

    def test_only_platform_admin_may_copy(self):
        self.client.force_login(User.objects.create(username="member", email="member@example.org"))
        self.assertEqual(self.client.post(self.revise, self.data).status_code, 403)
