from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import BusinessEntityMembership, User
from apps.stores.models import BusinessEntity
from .models import BillingStatement, BusinessSubscription, PlanChangeRequest, SubscriptionPlan
from .registry import synchronize


@override_settings(OTP_LOGIN_INTEGRATION_ENABLED=False, ERP_BUSINESS_WORKSPACE_ENABLED=True)
class OwnerPlanChanges(TestCase):
    def setUp(self):
        synchronize(dry_run=False)
        self.admin = User.objects.create(username="platform", email="platform@example.org",
                                         is_staff=True, is_superuser=True)
        self.owner = User.objects.create(username="owner", email="owner@example.org")
        self.business = BusinessEntity.objects.create(code="MART", registered_name="Market", primary_owner=self.owner)
        BusinessEntityMembership.objects.update_or_create(
            user=self.owner, business_entity=self.business, defaults={"role": "owner", "is_active": True})
        self.old = SubscriptionPlan.objects.create(code="basic", version=1)
        self.old.modules.add("aes.retail.catalog")
        self.new = SubscriptionPlan.objects.create(code="complete", version=2, price=500,
                                                    cycle="monthly", is_public=True)
        self.new.modules.add("aes.retail.catalog", "aes.retail.customers")
        self.sub = BusinessSubscription.objects.create(
            business=self.business, plan=self.old, starts_at=timezone.now(), ends_at=timezone.now()+timedelta(days=20))
        self.url = reverse("core:compare_plans", args=[self.business.pk])
        self.client.force_login(self.owner)
        self.select(self.business)

    def select(self, business):
        self.client.post(reverse("stores:business_workspace_select"), {"business": business.pk})

    def submit(self):
        page = self.client.get(self.url)
        self.assertContains(page, "Customers")
        self.payload = {"offer": page.context["options"][0]["token"]}
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 302)
        item = PlanChangeRequest.objects.get(subscription=self.sub)
        self.decision = reverse("core:decide_plan_change", args=[item.pk])
        return item

    def test_owner_to_admin_and_replay(self):
        self.assertContains(self.client.get(reverse("core:my_subscription")), self.url)
        item = self.submit()
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        data = {"decision": "approve", "reason": "Reviewed"}
        self.assertEqual(self.client.post(self.decision, data).status_code, 403)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.old)
        end = self.sub.ends_at
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:plan_changes")), self.decision)
        self.assertEqual(self.client.post(self.decision, data).status_code, 302)
        self.assertEqual(self.client.post(self.decision, data).status_code, 403)
        self.sub.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(item.status, "approved")
        self.assertEqual(self.sub.plan, self.new)
        self.assertEqual(self.sub.ends_at, end)

    def test_isolation_and_withdrawal(self):
        item = self.submit()
        other = BusinessEntity.objects.create(code="OTHER", registered_name="Other", primary_owner=self.owner)
        BusinessEntityMembership.objects.update_or_create(
            user=self.owner, business_entity=other, defaults={"role": "owner", "is_active": True})
        self.select(other)
        data = {"operation": "withdraw", "change": item.pk}
        self.assertIn(self.client.post(self.url, data).status_code, (403, 404))
        self.select(self.business)
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.status, "withdrawn")

    def test_billing_and_changed_offer_prevent_approval(self):
        item = self.submit()
        self.client.force_login(self.admin)
        bill = BillingStatement.objects.create(subscription=self.sub, plan=self.old, amount=100,
            cycle="monthly", due=timezone.localdate(), previous_end=self.sub.ends_at)
        data = {"decision": "approve", "reason": "Reviewed"}
        self.assertEqual(self.client.post(self.decision, data).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "pending")
        bill.status = "void"
        bill.save()
        self.new.is_public = False
        self.new.save()
        self.assertEqual(self.client.post(self.decision, data).status_code, 302)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.old)
        self.assertEqual(self.client.post(self.decision, dict(data, decision="decline")).status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "declined")

    def test_private_and_reduced_coverage(self):
        self.new.is_public = False
        self.new.save()
        self.assertFalse(self.client.get(self.url).context["options"])
        self.new.is_public = True
        self.new.save()
        self.new.modules.remove("aes.retail.catalog")
        option = self.client.get(self.url).context["options"][0]
        self.assertFalse(option["token"])
        self.assertTrue(option["removed"])
