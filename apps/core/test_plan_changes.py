from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command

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
        # Advancing to the term boundary must not also expire the admin login.
        self.sub = BusinessSubscription.objects.create(
            business=self.business, plan=self.old, starts_at=timezone.now(), ends_at=timezone.now() + timedelta(minutes=5))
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
        self.assertTrue(option["token"])
        self.assertTrue(option["deferred"])
        self.assertTrue(option["removed"])
        self.sub.ends_at = None
        self.sub.save()
        self.assertFalse(self.client.get(self.url).context["options"][0]["token"])

    def cancel(self):
        token = self.client.get(self.url).context["cancel_token"]
        data = {"operation": "cancel", "terms": token, "ack": "on"}
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        return PlanChangeRequest.objects.get(subscription=self.sub), data

    def test_cancel_and_undo_prevent_replay(self):
        change, data = self.cancel()
        self.assertContains(self.client.get(self.url), "Undo cancellation")
        self.assertEqual(self.client.post(self.url, {"operation": "withdraw", "change": change.pk}).status_code, 302)
        self.assertEqual(self.client.post(self.url, data).status_code, 403)
        change.refresh_from_db()
        self.assertEqual(change.status, "withdrawn")
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.is_active)

    def test_cancellation_only_at_term(self):
        change, _ = self.cancel()
        call_command("process_subscription_changes", apply=True, stdout=StringIO())
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.is_active)
        with patch("apps.core.plan_changes.timezone.now", return_value=self.sub.ends_at):
            call_command("process_subscription_changes", stdout=StringIO())
            change.refresh_from_db()
            self.assertEqual(change.status, "scheduled")
            call_command("process_subscription_changes", apply=True, stdout=StringIO())
        self.sub.refresh_from_db()
        self.assertFalse(self.sub.is_active)
        change.refresh_from_db()
        self.assertEqual(change.status, "cancelled")

    def test_deferred_approval_keeps_paid_term_and_requires_renewal(self):
        self.new.modules.remove("aes.retail.catalog")
        end = self.sub.ends_at
        change = self.submit()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:plan_changes")), "Approve for renewal")
        response = self.client.post(self.decision, {"decision": "approve", "reason": "At renewal"})
        self.assertEqual(response.status_code, 302)
        self.assertContains(self.client.get(reverse("core:plan_changes"), {"scheduled": "1"}), "At renewal")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.old)
        self.assertEqual(self.sub.ends_at, end)
        issue = reverse("core:subscription_issue", args=[self.business.pk])
        self.assertEqual(self.client.get(issue).status_code, 302)
        with patch("apps.core.plan_changes.timezone.now", return_value=end):
            call_command("process_subscription_changes", apply=True, stdout=StringIO())
            out = StringIO()
            call_command("process_subscription_changes", apply=True, stdout=out)
            self.assertIn("0 due requests", out.getvalue())
            self.sub.refresh_from_db()
            self.assertEqual(self.sub.plan, self.new)
            self.assertEqual(self.sub.ends_at, end)
            self.assertEqual(self.client.get(issue).status_code, 200)
        change.refresh_from_db()
        self.assertEqual(change.status, "applied")

    def test_changed_target_is_blocked_at_expiry(self):
        from django.core.management.base import CommandError
        self.new.modules.remove("aes.retail.catalog")
        item = self.submit()
        self.client.force_login(self.admin)
        self.client.post(self.decision, {"decision": "approve", "reason": "Reviewed"})
        self.new.is_active = False
        self.new.save()
        with patch("apps.core.plan_changes.timezone.now", return_value=self.sub.ends_at):
            with self.assertRaises(CommandError):
                call_command("process_subscription_changes", apply=True, stdout=StringIO())
            self.client.post(self.decision, {"decision": "release", "reason": "Unavailable"})
        self.sub.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(item.status, "blocked")
        self.assertEqual(self.sub.plan, self.old)
