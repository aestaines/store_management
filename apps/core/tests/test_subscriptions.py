from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.audit_logs.models import AuditLog
from apps.core.entitlements import module_status
from apps.core.functional_roles import planning_actions
from apps.core.models import BusinessSubscription, RegisteredModule, SubscriptionPlan
from apps.core.navigation import build_navigation
from apps.stores.models import BusinessEntity

POS = "aes.retail.pos"
CAT = "aes.retail.catalog"


class SubscriptionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin", "admin@example.test", "test")
        cls.a = BusinessEntity.objects.create(code="HM", registered_name="Harbor Market")
        cls.b = BusinessEntity.objects.create(code="CT", registered_name="Cedar Trading")
        cls.setup_url = reverse("core:subscription_setup")
        cls.publish_url = reverse("core:subscription_publish")
        cls.index = reverse("core:subscriptions")
        cls.manage = reverse("core:subscription_manage", args=[cls.a.pk])

    def setUp(self):
        self.client.force_login(self.admin)

    def confirm(self, url, data):
        response = self.client.post(url, data)
        self.assertTrue(response.context["token"])
        return self.client.post(url, {**data, "confirm": response.context["token"]})

    def publish(self, version=1, modules=(POS,)):
        self.client.post(self.setup_url)
        data = {"code": "retail", "version": version, "modules": modules}
        self.assertRedirects(self.confirm(self.publish_url, data), reverse("core:subscription_plans"))
        return SubscriptionPlan.objects.get(code="retail", version=version)

    def enroll(self, plan, business, **changes):
        data = {"plan": plan.pk, "state": "active", "reason": "Initial setup", **changes}
        self.assertRedirects(self.confirm(reverse("core:subscription_manage", args=[business.pk]), data), self.index)

    def test_presentation_preserves_used_plan_terms(self):
        plan = self.publish()
        self.enroll(plan, self.a)
        url = reverse("core:subscription_presentation", args=[plan.pk])
        modules = set(plan.modules.values_list("pk", flat=True))
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertRedirects(self.client.post(url, {
            "display_name": "POS Professional", "description": "Retail operations",
            "display_order": 2, "marketing_label": "Popular", "is_featured": "on",
            "code": "tampered", "price": "999", "version": 99,
        }), reverse("core:subscription_plans"))
        plan.refresh_from_db()
        self.assertEqual(plan.public_name, "POS Professional")
        self.assertEqual(plan.code, "retail")
        self.assertEqual(plan.version, 1)
        self.assertIsNone(plan.price)
        self.assertEqual(set(plan.modules.values_list("pk", flat=True)), modules)
        self.assertEqual(BusinessSubscription.objects.get(business=self.a).plan_id, plan.pk)
        self.assertTrue(AuditLog.objects.filter(user=self.admin, message="Updated subscription plan presentation.").exists())
        user = User.objects.create_user(username="presentation-user", email="presentation@example.test")
        self.client.force_login(user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"display_name": "Unauthorized"}).status_code, 403)

    def test_public_name_fallback(self):
        self.assertEqual(SubscriptionPlan(code="pos_pro").public_name, "POS Pro")

    def test_only_platform_admin_can_view_or_write(self):
        owner = User.objects.create_user(username="owner", email="o@example.test")
        self.client.force_login(owner)
        self.assertNotIn(self.index, [link.get("href") for link in build_navigation(owner, "")])
        for url in (self.index, reverse("core:subscription_plans"), self.publish_url, self.manage, self.setup_url):
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertFalse(RegisteredModule.objects.exists())

    def test_fresh_setup_revision_dependencies_and_protected_modules(self):
        self.assertContains(self.client.get(self.index), "Initialize registry")
        self.assertEqual(self.client.get(self.setup_url).status_code, 405)
        plan = self.publish()
        self.assertEqual(set(plan.modules.values_list("pk", flat=True)),
                         {POS, CAT, "aes.retail.sales", "aes.retail.inventory"})
        self.assertFalse(BusinessSubscription.objects.exists())
        for key in ("aes.platform.users", "unknown"):
            result = self.client.post(self.publish_url, {"code": "new", "version": 2, "modules": [key]})
            self.assertIn("modules", result.context["form"].errors)
        conflict = self.client.post(self.publish_url, {"code": "retail", "version": 1, "modules": [CAT]})
        self.assertIn("version", conflict.context["form"].errors)
        self.assertEqual(plan.modules.count(), 4)
        RegisteredModule.objects.filter(pk=POS).update(available=False)
        self.client.post(self.setup_url)
        self.assertFalse(RegisteredModule.objects.get(pk=POS).available)
        self.assertContains(self.client.get(self.manage, {"plan": plan.pk}), "unavailable modules")

    def test_suspension_revision_switch_and_renewal_are_business_specific(self):
        plan = self.publish()
        for business in (self.a, self.b):
            self.enroll(plan, business)
        self.assertIn(POS + ".open", planning_actions(self.a.pk))
        self.enroll(plan, self.a, suspended=[CAT])
        self.assertEqual(module_status(business_id=self.a.pk, key=POS).reason, "suspended")
        self.assertTrue(module_status(business_id=self.b.pk, key=POS).entitled)
        replacement = self.publish(2, ["aes.retail.customers"])
        self.enroll(replacement, self.a)
        self.assertEqual(BusinessSubscription.objects.get(business=self.b).plan, plan)
        self.assertEqual(module_status(business_id=self.a.pk, key=POS).reason, "outside_plan")
        restored = self.client.get(self.manage, {"plan": plan.pk})
        self.assertIn(CAT, restored.context["form"]["suspended"].value())
        self.enroll(plan, self.a, state="paused")
        self.assertFalse(planning_actions(self.a.pk))
        self.assertNotContains(self.client.get(self.index, {"status": "Paused"}), self.b.registered_name)
        end = timezone.localtime() + timedelta(days=30)
        self.enroll(plan, self.a, ends_at=end.strftime("%Y-%m-%dT%H:%M"))
        self.assertIn(POS + ".open", planning_actions(self.a.pk))
        self.assertTrue(AuditLog.objects.filter(user=self.admin, message="Initial setup").exists())

    def test_review_rejects_replay_tampering_and_cross_business_posts(self):
        plan = self.publish()
        data = {"plan": plan.pk, "state": "active", "reason": "Review"}
        token = self.client.post(self.manage, data).context["token"]
        data["confirm"] = token
        self.client.post(reverse("core:subscription_manage", args=[self.b.pk]), data)
        self.client.post(self.manage, dict(data, state="paused"))
        self.assertFalse(BusinessSubscription.objects.exists())
        self.assertEqual(self.client.post(self.manage, data).status_code, 302)
        self.assertContains(self.client.post(self.manage, data), "review expired or changed")

    def test_invalid_terms_suspensions_and_audit_failure(self):
        plan = self.publish(modules=[CAT, "aes.platform.help"])
        data = {"plan": plan.pk, "state": "active", "reason": "Review"}
        for field, value in (("ends_at", "2000-01-01T00:00"), ("suspended", [POS]),
                             ("suspended", ["aes.platform.help"]), ("reason", "")):
            response = self.client.post(self.manage, {**data, field: value})
            self.assertIn(field, response.context["form"].errors)
        with patch("apps.core.subscriptions.record", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.confirm(self.manage, data)
        self.assertFalse(BusinessSubscription.objects.exists())

    def test_unused_revision_edit_and_confirmed_delete(self):
        plan = self.publish()
        edit = reverse("core:subscription_edit", args=[plan.pk])
        delete = reverse("core:subscription_delete", args=[plan.pk])
        listing = reverse("core:subscription_plans")
        self.assertContains(self.client.get(listing), edit)
        old = self.client.get(delete).context["token"]
        self.assertTrue(SubscriptionPlan.objects.filter(pk=plan.pk).exists())
        data = {"code": "starter", "version": 3, "modules": [CAT], "price": "349.00", "cycle": "monthly"}
        self.assertRedirects(self.confirm(edit, data), listing)
        plan.refresh_from_db()
        self.assertEqual((plan.code, plan.version, plan.price), ("starter", 3, 349))
        self.assertEqual(list(plan.modules.values_list("pk", flat=True)), [CAT])
        self.assertContains(self.client.post(delete, {"confirm": old}), "review expired or changed")
        self.client.post(delete)
        self.assertTrue(SubscriptionPlan.objects.filter(pk=plan.pk).exists())
        token = self.client.get(delete).context["token"]
        self.assertRedirects(self.client.post(delete, {"confirm": token}), listing)
        self.assertFalse(SubscriptionPlan.objects.filter(pk=plan.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="delete", user=self.admin, old_values__code="starter").exists())

    def test_protect_used_and_replaced_plans_even_after_review(self):
        plan = self.publish()
        delete = reverse("core:subscription_delete", args=[plan.pk])
        edit = reverse("core:subscription_edit", args=[plan.pk])
        token = self.client.get(delete).context["token"]
        data = {"code": "changed", "version": 1, "modules": [CAT]}
        data["confirm"] = self.client.post(edit, data).context["token"]
        self.enroll(plan, self.a, state="paused")
        self.client.post(edit, data)
        self.client.post(delete, {"confirm": token})
        plan.refresh_from_db()
        self.assertEqual(plan.code, "retail")
        replacement = self.publish(2)
        self.enroll(replacement, self.a)
        self.assertNotContains(self.client.get(reverse("core:subscription_plans")), edit)
        self.assertRedirects(self.client.get(edit), reverse("core:subscription_plans"))
        self.client.post(delete, {"confirm": token})
        self.assertTrue(SubscriptionPlan.objects.filter(pk=plan.pk).exists())

    def test_only_admin_maintains_unused_plans(self):
        plan = self.publish()
        self.client.force_login(User.objects.create_user(username="staff", email="staff@example.test"))
        for name in ("subscription_edit", "subscription_delete"):
            url = reverse("core:" + name, args=[plan.pk])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {}).status_code, 403)

    def test_module_access_review_warns_and_restores_covered_modules(self):
        plan = self.publish()
        page = self.client.get(self.manage, {"plan": plan.pk})
        self.assertContains(page, "Enable all")
        self.assertContains(page, "Suspend access")
        self.assertFalse(page.context["form"]["suspended"].value())
        keys = list(plan.modules.values_list("pk", flat=True))
        data = {"plan": plan.pk, "state": "active", "reason": "Test suspension", "suspended": keys}
        review = self.client.post(self.manage, data)
        self.assertContains(review, "No covered modules will be available.")
        self.assertContains(review, "Return to settings")
        self.assertFalse(BusinessSubscription.objects.exists())
        self.assertRedirects(self.client.post(self.manage, {**data, "confirm": review.context["token"]}), self.index)
        self.assertEqual(BusinessSubscription.objects.get(business=self.a).suspended_modules.count(), len(keys))
        self.enroll(plan, self.a)
        self.assertFalse(BusinessSubscription.objects.get(business=self.a).suspended_modules.exists())
        self.assertTrue(module_status(business_id=self.a.pk, key=POS).entitled)
