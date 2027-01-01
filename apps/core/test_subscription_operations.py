"""Regression for the real owner request, administrator review and payment flow."""
from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from .billing import next_end
from .models import BillingNotice, BillingStatement, BusinessSubscription, PlanChangeRequest, SubscriptionPayment, SubscriptionPlan
from .registry import synchronize


def proof():
    data = BytesIO()
    Image.new("RGB", (10, 10)).save(data, "PNG")
    return SimpleUploadedFile("proof.png", data.getvalue(), content_type="image/png")


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
@skipUnlessDBFeature("has_select_for_update")
class SubscriptionOperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        synchronize(dry_run=False)
        cls.admin = User.objects.create_superuser("opsadmin", "admin@example.test", "password")
        cls.owner = User.objects.create_user("opsowner", email="owner@example.test")
        cls.other = User.objects.create_user("opsother", email="other@example.test")
        cls.business = create_business_entity(owner=cls.owner, code="MART", registered_name="Demo Market")
        cls.other_business = create_business_entity(owner=cls.other, code="OTHER", registered_name="Other Business")
        cls.old = SubscriptionPlan.objects.create(code="standard", version=1, price=1000, cycle="monthly", is_public=True)
        cls.old.modules.add("aes.retail.catalog")
        cls.new = SubscriptionPlan.objects.create(code="ultimate", version=2, price=2000, cycle="monthly", is_public=True)
        cls.new.modules.add("aes.retail.catalog", "aes.retail.customers")
        start = timezone.now() - timedelta(days=10)
        cls.sub = BusinessSubscription.objects.create(business=cls.business, plan=cls.old,
            starts_at=start, ends_at=next_end(start, "monthly"))
        cls.other_sub = BusinessSubscription.objects.create(business=cls.other_business, plan=cls.old,
            starts_at=start, ends_at=next_end(start, "monthly"))

    def login_owner(self, user=None, business=None):
        self.client.force_login(user or self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": (business or self.business).pk})

    def request_upgrade(self):
        self.login_owner()
        compare = reverse("core:compare_plans", args=[self.business.pk])
        response = self.client.get(compare)
        choice = next(row for row in response.context["options"] if row["plan"] == self.new)
        self.client.post(compare, {"offer": choice["token"]})
        return PlanChangeRequest.objects.get(subscription=self.sub)

    def issue_upgrade(self, item):
        self.client.force_login(self.admin)
        url = reverse("core:upgrade_statement", args=[item.pk])
        data = {"due": timezone.localdate().isoformat(), "instructions": "Test payment instructions"}
        review = self.client.post(url, data)
        self.assertContains(review, "Issue upgrade statement")
        self.client.post(url, dict(data, confirm=review.context["token"]))
        return BillingStatement.objects.get(upgrade=item)

    def submit_proof(self, bill, ref):
        self.login_owner()
        url = reverse("core:statement", args=[bill.pk])
        self.client.post(url, {"operation": "submit", "method": "gcash", "reference": ref,
                               "amount": str(bill.amount), "proof": proof()})
        bill.refresh_from_db()
        self.assertEqual(bill.status, "review")
        return bill.payments.get(reviewed_at=None)

    def test_request_notification_quote_payment_and_activation(self):
        item = self.request_upgrade()
        self.assertContains(self.client.get(reverse("core:my_subscription")), "Awaiting administrator review")
        self.assertEqual(self.client.get(reverse("core:subscriptions")).status_code, 403)
        self.client.force_login(self.admin)
        index = self.client.get(reverse("core:subscriptions"))
        self.assertContains(index, "Subscription Operations Center")
        self.assertEqual(index.context["operations"]["requests"], 1)
        notice = BillingNotice.objects.get(recipient=self.admin, module="plan_change")
        self.assertRedirects(self.client.post(reverse("core:open_notice", args=[notice.pk])),
                             reverse("core:plan_changes") + "?q=MART", fetch_redirect_response=False)
        queue = self.client.get(reverse("core:plan_changes"), {"q": "MART"})
        self.assertContains(queue, "Preview prorated charge")
        self.assertEqual(self.client.get(reverse("core:plan_changes"), {"q": "OTHER"}).context["page_obj"].paginator.count, 0)
        bill = self.issue_upgrade(item)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.old)
        self.login_owner()
        self.assertContains(self.client.get(reverse("core:my_subscription")), "View statement / Submit payment")
        pay = self.submit_proof(bill, "UNIQUE-001")
        self.assertContains(self.client.get(reverse("core:my_subscription")), "do not submit another payment")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("core:subscriptions")).context["operations"]["review"], 1)
        url = reverse("core:statement", args=[bill.pk])
        self.assertContains(self.client.get(url), "Approve and upgrade")
        end = self.sub.ends_at
        data = {"operation": "approve", "payment": pay.pk, "verified": "on"}
        self.client.post(url, data)
        self.client.post(url, data)
        self.sub.refresh_from_db()
        bill.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual((self.sub.plan_id, self.sub.ends_at, bill.status, item.status),
                         (self.new.pk, end, "paid", "approved"))
        self.assertEqual(bill.payments.count(), 1)

    def test_pending_request_blocks_manual_terms_and_renewal(self):
        item = self.request_upgrade()
        self.client.force_login(self.admin)
        manage = reverse("core:subscription_manage", args=[self.business.pk])
        self.assertContains(self.client.get(manage), "Review plan request")
        data = {"plan": self.new.pk, "state": "active", "ends_at": timezone.localtime(self.sub.ends_at).strftime("%Y-%m-%dT%H:%M:%S"),
                "reason": "Bypass pending request"}
        self.assertContains(self.client.post(manage, data), "Resolve the pending or scheduled plan change")
        issue = reverse("core:subscription_issue", args=[self.business.pk])
        self.assertRedirects(self.client.get(issue), manage, fetch_redirect_response=False)
        self.assertFalse(BillingStatement.objects.filter(subscription=self.sub).exists())
        decision = reverse("core:decide_plan_change", args=[item.pk])
        self.client.post(decision, {"decision": "approve", "reason": "No payment confirmed"})
        self.sub.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual((self.sub.plan_id, item.status), (self.old.pk, "pending"))
        self.client.post(decision, {"decision": "approve", "reason": "Authorized waiver", "manual_override": "on"})
        self.sub.refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(self.sub.plan_id, self.new.pk)
        self.assertIn("Manual payment arrangement confirmed", item.reason)

    def test_same_price_revision_without_charge(self):
        self.new.price = self.old.price
        self.new.save(update_fields=["price"])
        item = self.request_upgrade()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:plan_changes")), "Approve same-price upgrade")
        self.client.post(reverse("core:decide_plan_change", args=[item.pk]), {"decision": "approve", "reason": "No additional charge"})
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.new)
        self.assertFalse(BillingStatement.objects.filter(subscription=self.sub).exists())

    def test_duplicate_reference_reconciliation_private_and_safe(self):
        item = self.request_upgrade()
        bill = self.issue_upgrade(item)
        existing = BillingStatement.objects.create(subscription=self.other_sub, plan=self.old,
            amount=self.old.price, cycle="monthly", previous_end=self.other_sub.ends_at,
            due=timezone.localdate(), status="paid")
        SubscriptionPayment.objects.create(statement=existing, submitted_by=self.admin, reviewed_by=self.admin,
            reviewed_at=timezone.now(), reference="abc", method="gcash", verified_key="gcash:ABC")
        payment = self.submit_proof(bill, "ABC")
        url = reverse("core:statement", args=[bill.pk])
        self.assertNotContains(self.client.get(url), "Other Business")
        self.client.force_login(self.admin)
        page = self.client.get(url)
        self.assertContains(page, f"Review original statement #{existing.pk}")
        self.assertContains(page, "Other Business")
        self.assertNotContains(page, "Approve and upgrade")
        self.client.post(url, {"operation": "approve", "payment": payment.pk, "verified": "on"})
        bill.refresh_from_db()
        self.sub.refresh_from_db()
        self.assertEqual(bill.status, "review")
        self.assertEqual(self.sub.plan, self.old)
        self.assertEqual(SubscriptionPayment.objects.filter(verified_key="gcash:ABC").count(), 1)
        self.client.post(url, {"operation": "reject", "payment": payment.pk, "reason": "Duplicate reference"})
        bill.refresh_from_db()
        self.assertEqual(bill.status, "open")
        self.assertContains(self.client.get(url), "Duplicate reference")
        self.login_owner(self.other, self.other_business)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_initial_payment_gates_first_term_and_rejects_duplicate_activation(self):
        first = create_business_entity(owner=self.owner, code="NEW-MART", registered_name="New Market")
        self.client.force_login(self.admin)
        manage = reverse("core:subscription_manage", args=[first.pk])
        self.assertContains(self.client.get(manage, {"plan": self.new.pk}), "Issue initial-payment statement")
        terms = {"plan": self.new.pk, "state": "active", "reason": "No payment"}
        self.assertContains(self.client.post(manage, terms), "Exceptional manual enrollment requires explicit acknowledgement")
        self.assertFalse(BusinessSubscription.objects.filter(business=first).exists())
        issue = reverse("core:subscription_initial_issue", args=[first.pk])
        data = {"plan": self.new.pk, "due": timezone.localdate().isoformat(), "instructions": "Test initial payment"}
        review = self.client.post(issue, data)
        self.assertTrue(review.context["token"])
        data["confirm"] = review.context["token"]
        response = self.client.post(issue, data)
        sub = BusinessSubscription.objects.get(business=first)
        bill = BillingStatement.objects.get(subscription=sub)
        url = reverse("core:statement", args=[bill.pk])
        self.assertEqual(response.url, url)
        self.assertEqual(self.client.post(issue, data).url, url)
        self.assertTrue(sub.initial_payment_pending)
        self.assertFalse(sub.is_active)
        self.assertIsNone(sub.ends_at)
        self.assertTrue(bill.initial_payment)
        self.assertEqual(bill.amount, self.new.price)
        self.assertContains(self.client.get(manage), "Awaiting initial payment")
        self.login_owner(self.owner, first)
        self.assertContains(self.client.get(reverse("core:my_subscription")), "View initial-payment statement")
        self.client.post(url, {"operation": "submit", "method": "gcash", "reference": "FIRST-001",
                              "amount": str(bill.amount), "proof": proof()})
        sub.refresh_from_db()
        bill.refresh_from_db()
        self.assertFalse(sub.is_active)
        self.assertEqual(bill.status, "review")
        pay = bill.payments.get()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), "Approve and activate")
        self.client.post(url, {"operation": "approve", "payment": pay.pk, "verified": "on"})
        sub.refresh_from_db()
        bill.refresh_from_db()
        self.assertFalse(sub.initial_payment_pending)
        self.assertTrue(sub.is_active)
        self.assertEqual(sub.ends_at, next_end(sub.starts_at, bill.cycle))
        self.assertEqual(bill.status, "paid")
        self.assertEqual(bill.renewed_until, sub.ends_at)
        old_end = sub.ends_at
        self.client.post(url, {"operation": "approve", "payment": pay.pk, "verified": "on"})
        sub.refresh_from_db()
        self.assertEqual(old_end, sub.ends_at)

    def test_cancelled_initial_statement_can_be_reissued_without_access(self):
        first = create_business_entity(owner=self.owner, code="CANCEL-NEW", registered_name="New Enrollment")
        self.client.force_login(self.admin)
        issue = reverse("core:subscription_initial_issue", args=[first.pk])
        data = {"plan": self.new.pk, "due": timezone.localdate().isoformat(), "instructions": "Test"}
        token = self.client.post(issue, data).context["token"]
        self.client.post(issue, dict(data, confirm=token))
        sub = BusinessSubscription.objects.get(business=first)
        bill = BillingStatement.objects.get(subscription=sub)
        self.client.post(reverse("core:statement", args=[bill.pk]), {"operation": "void"})
        sub.refresh_from_db()
        bill.refresh_from_db()
        self.assertEqual(bill.status, "void")
        self.assertTrue(sub.initial_payment_pending)
        self.assertFalse(sub.is_active)
        token = self.client.post(issue, data).context["token"]
        self.client.post(issue, dict(data, confirm=token))
        self.assertEqual(BillingStatement.objects.filter(subscription=sub, initial_payment=True).count(), 2)
        self.assertEqual(BillingStatement.objects.filter(subscription=sub, status="open").count(), 1)

    def test_manual_upgrade_charge_for_custom_term_still_requires_payment(self):
        self.sub.ends_at = self.sub.ends_at + timedelta(days=20)
        self.sub.save(update_fields=["ends_at"])
        item = self.request_upgrade()
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:plan_changes")), "Prepare manual upgrade statement")
        url = reverse("core:upgrade_statement", args=[item.pk])
        data = {"due": timezone.localdate().isoformat(), "instructions": "Transfer separately",
                "amount": "125", "pricing_reason": "Agreed remaining term price difference"}
        review = self.client.post(url, data)
        self.assertTrue(review.context["manual"])
        self.assertTrue(review.context["token"])
        self.client.post(url, dict(data, confirm=review.context["token"]))
        bill = BillingStatement.objects.get(upgrade=item)
        self.assertEqual(str(bill.amount), "125.00")
        self.assertEqual(bill.calculation["mode"], "manual")
        end = self.sub.ends_at
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.old)
        payment = self.submit_proof(bill, "MANUAL-CHARGE-01")
        self.client.force_login(self.admin)
        self.client.post(reverse("core:statement", args=[bill.pk]), {"operation": "approve", "payment": payment.pk, "verified": "on"})
        bill.refresh_from_db()
        self.sub.refresh_from_db()
        self.assertEqual((self.sub.plan, self.sub.ends_at, bill.status), (self.new, end, "paid"))

    def test_manual_paid_plan_edit_requires_exception_acknowledgement(self):
        self.client.force_login(self.admin)
        manage = reverse("core:subscription_manage", args=[self.business.pk])
        data = {"plan": self.new.pk, "state": "active", "reason": "Authorized manual arrangement",
                "ends_at": timezone.localtime(self.sub.ends_at).strftime("%Y-%m-%dT%H:%M:%S")}
        self.assertContains(self.client.post(manage, data), "Paid plan or term changes require explicit exceptional manual authorization.")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.old)
        data["manual_terms"] = "on"
        review = self.client.post(manage, data)
        self.assertTrue(review.context["token"])
        self.client.post(manage, dict(data, confirm=review.context["token"]))
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.plan, self.new)
        self.assertFalse(BillingStatement.objects.filter(subscription=self.sub).exists())
