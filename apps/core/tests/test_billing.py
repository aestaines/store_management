from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import patch

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.core.billing import next_end
from apps.core.models import BillingStatement, BusinessSubscription, SubscriptionPlan, SubscriptionPayment
from apps.core.registry import synchronize


def image():
    content = BytesIO()
    Image.new("RGB", (10, 10)).save(content, "PNG")
    return SimpleUploadedFile("proof.png", content.getvalue(), content_type="image/png")


class BillingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin", "admin@example.test", "test")
        cls.owner = User.objects.create_user(username="owner", email="owner@example.test")
        cls.other = User.objects.create_user(username="other", email="other@example.test")
        cls.business = create_business_entity(owner=cls.owner, code="HM", registered_name="Harbor Market")
        create_business_entity(owner=cls.other, code="CT", registered_name="Cedar Trading")
        cls.plan = SubscriptionPlan.objects.create(code="retail", version=1, price=999, cycle="monthly")
        synchronize(dry_run=False)
        cls.plan.modules.add("aes.retail.catalog")
        now = timezone.now().replace(microsecond=0)
        cls.sub = BusinessSubscription.objects.create(
            business=cls.business, plan=cls.plan, starts_at=now, ends_at=now + timedelta(days=5))
        cls.issue_url = reverse("core:subscription_issue", args=[cls.business.pk])
        cls.dashboard = reverse("core:my_subscription")
        cls.ledger = reverse("core:subscription_billing")

    def issue(self):
        self.client.force_login(self.admin)
        self.sub.refresh_from_db()
        response = self.client.post(self.issue_url, {"plan": self.plan.pk, "end": self.sub.ends_at.isoformat(),
            "due": timezone.localdate(), "instructions": "Use the test destination"})
        self.assertEqual(response.status_code, 302)
        return response.url

    def submit(self, url, reference="ABC1"):
        self.client.force_login(self.owner)
        return self.client.post(url, {"operation": "submit", "method": "gcash", "reference": reference,
                                      "amount": "999", "proof": image()})

    def test_review_renewal_once_and_private_proof(self):
        url = self.issue()
        self.assertEqual(self.issue(), url)
        self.assertEqual(self.submit(url).status_code, 302)
        pay = SubscriptionPayment.objects.get()
        proof = reverse("core:statement_proof", args=[pay.pk])
        self.assertContains(self.client.get(url), "View proof")
        self.assertEqual(self.client.get(proof)["Content-Type"], "image/jpeg")
        self.assertContains(self.client.get(self.dashboard), "Expires within 7 days")
        self.assertEqual(self.client.get(self.ledger).status_code, 403)
        data = {"operation": "approve", "payment": pay.pk, "verified": "on"}
        self.client.post(url, data)
        self.assertEqual(BillingStatement.objects.get().status, "review")
        self.client.force_login(self.other)
        for path in (url, proof):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.post(url, data).status_code, 404)
        self.assertNotContains(self.client.get(self.dashboard), "Harbor Market")
        self.assertEqual(self.client.get(self.issue_url).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(url, data)
        self.client.post(url, data)
        expected = next_end(self.sub.ends_at, "monthly")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ends_at, expected)
        self.assertEqual(BillingStatement.objects.get().status, "paid")
        response = self.client.get(self.ledger)
        self.assertEqual(response.context["month"], 999)
        self.assertEqual(response.context["outstanding"], 0)

    def test_reject_resubmit_and_stale_review(self):
        url = self.issue()
        self.submit(url)
        old = SubscriptionPayment.objects.get()
        self.client.force_login(self.admin)
        self.client.post(url, {"operation": "reject", "payment": old.pk, "reason": "Reference mismatch"})
        self.assertContains(self.client.get(url), "Reference mismatch")
        self.submit(url)
        self.client.force_login(self.admin)
        self.client.post(url, {"operation": "approve", "payment": old.pk, "verified": "on"})
        self.assertEqual(BillingStatement.objects.get().status, "review")
        self.assertEqual(SubscriptionPayment.objects.count(), 2)

    def test_direct_payment_preserves_pause_and_prevents_reference_reuse(self):
        self.sub.is_active = False
        self.sub.save()
        url = self.issue()
        data = {"operation": "submit", "method": "bank", "reference": "bank-01", "amount": "999", "verified": "on"}
        self.client.post(url, data)
        url = self.issue()
        self.client.post(url, dict(data, reference="BANK-01"))
        self.sub.refresh_from_db()
        self.assertFalse(self.sub.is_active)
        self.assertEqual(SubscriptionPayment.objects.count(), 1)
        self.assertEqual(BillingStatement.objects.filter(status="open").count(), 1)
        self.client.post(url, {"operation": "void"})
        self.assertEqual(BillingStatement.objects.filter(status="void").count(), 1)

    def test_invalid_file_amount_and_rollback(self):
        url = self.issue()
        self.client.force_login(self.owner)
        data = {"operation": "submit", "method": "bank", "reference": "bank-02", "amount": "999"}
        response = self.client.post(url, dict(data, proof=SimpleUploadedFile("bad.jpg", b"not a picture")))
        self.assertIn("proof", response.context["form"].errors)
        self.client.post(url, dict(data, amount="1", proof=image()))
        self.assertFalse(SubscriptionPayment.objects.exists())
        self.client.force_login(self.admin)
        with patch("apps.core.billing.record", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(url, dict(data, verified="on"))
        self.assertFalse(SubscriptionPayment.objects.exists())
        self.assertEqual(BusinessSubscription.objects.get().ends_at, self.sub.ends_at)

    def test_calendar_and_open_ended(self):
        start = timezone.make_aware(datetime(2024, 1, 31, 8))
        feb = next_end(start, "monthly")
        self.assertEqual(feb.day, 29)
        self.assertEqual(next_end(feb, "annual").day, 28)
        self.client.force_login(self.admin)
        self.sub.ends_at = None
        self.sub.save()
        self.assertEqual(self.client.get(self.issue_url).status_code, 302)
        self.assertFalse(BillingStatement.objects.exists())

    def test_plan_price_requires_cycle_and_signed_review(self):
        self.client.force_login(self.admin)
        url = reverse("core:subscription_publish")
        data = {"price": "1299.00", "version": "2", "code": "retail", "modules": ["aes.retail.catalog"]}
        self.assertTrue(self.client.post(url, data).context["form"].errors)
        data["cycle"] = "annual"
        token = self.client.post(url, data).context["token"]
        self.client.post(url, dict(data, price="1", confirm=token))
        self.assertFalse(SubscriptionPlan.objects.filter(version=2).exists())
        self.client.post(url, dict(data, confirm=token))
        self.assertEqual(SubscriptionPlan.objects.get(version=2).price, 1299)
        self.assertEqual(BusinessSubscription.objects.get().plan.price, 999)

    def test_expired_term_renews_from_verification_and_blocks_manual_end_change(self):
        now = timezone.now().replace(microsecond=0)
        self.sub.starts_at = now - timedelta(days=60)
        self.sub.ends_at = now - timedelta(days=30)
        self.sub.save()
        url = self.issue()
        response = self.client.post(reverse("core:subscription_manage", args=[self.business.pk]), {
            "plan": self.plan.pk, "state": "active", "reason": "Manual update",
            "ends_at": (now + timedelta(days=3)).isoformat(),
        })
        self.assertContains(response, "Resolve the outstanding statement")
        self.client.post(url, {"operation": "submit", "method": "cash", "amount": 999,
                               "reference": "R-01", "verified": "on"})
        pay = SubscriptionPayment.objects.get()
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ends_at, next_end(pay.reviewed_at, "monthly"))
