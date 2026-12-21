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

    def test_admin_files_camera_and_private_download(self):
        from apps.core.models import PaymentAttachment
        url = self.issue()
        self.assertContains(self.client.get(url), 'capture="environment"')
        pdf = SimpleUploadedFile("receipt.pdf", b"%PDF-1.4\n%%EOF")
        self.client.post(url, {"operation": "submit", "method": "cash", "amount": 999, "verified": "on",
                               "reference": "R-01", "camera": image(), "attachments": [pdf, image()]})
        self.assertEqual(PaymentAttachment.objects.count(), 3)
        doc = PaymentAttachment.objects.get(media_type="application/pdf")
        download = reverse("core:payment_attachment", args=[doc.pk])
        self.assertContains(self.client.get(url), download)
        response = self.client.get(download)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4\n%%EOF")
        for user in (self.owner, self.other):
            self.client.force_login(user)
            self.assertEqual(self.client.get(download).status_code, 403)
            self.assertNotContains(self.client.get(self.dashboard), download)

    def test_office_files_on_approval_keep_original_proof(self):
        from zipfile import ZipFile
        from openpyxl import Workbook
        url = self.issue()
        self.submit(url)
        payment = SubscriptionPayment.objects.get()
        self.client.force_login(self.admin)
        sheet, word = BytesIO(), BytesIO()
        Workbook().save(sheet)
        with ZipFile(word, "w") as archive:
            archive.writestr("[Content_Types].xml", '<Types><Override PartName="/word/document.xml"/></Types>')
            archive.writestr("word/document.xml", "<document/>")
        self.client.post(url, {"operation": "approve", "verified": "on", "payment": payment.pk,
                               "attachments": [SimpleUploadedFile("schedule.xlsx", sheet.getvalue()),
                                               SimpleUploadedFile("details.docx", word.getvalue())]})
        payment.refresh_from_db()
        self.assertTrue(payment.proof)
        self.assertEqual(payment.attachments.count(), 2)
        self.assertEqual(payment.statement.status, "paid")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(url), "View proof")
        self.assertNotContains(self.client.get(url), "schedule.xlsx")

    def test_invalid_file_does_not_renew_and_audit_rollback_removes_files(self):
        from apps.core.models import PaymentAttachment
        url = self.issue()
        data = {"operation": "submit", "method": "bank", "amount": 999, "verified": "on", "reference": "ref"}
        for files in ([image(), SimpleUploadedFile("bad.pdf", b"plain text")],
                      [SimpleUploadedFile("file.xls", b"invalid")], [SimpleUploadedFile("bad.docx", b"bad")],
                      [SimpleUploadedFile("file.exe", b"invalid")], [image() for _ in range(6)],
                      [SimpleUploadedFile("large.png", b"x" * (5 * 1024 * 1024 + 1))]):
            self.client.post(url, dict(data, attachments=files))
        with patch("apps.core.billing.record", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(url, dict(data, attachments=image()))
        self.assertFalse(PaymentAttachment.objects.exists())
        self.assertFalse(SubscriptionPayment.objects.exists())
        self.assertEqual(BusinessSubscription.objects.get().ends_at, self.sub.ends_at)

    def test_notification_flow_and_scoped_links(self):
        from django.core import mail
        from apps.core.models import BillingNotice
        url = self.issue()
        with self.captureOnCommitCallbacks(execute=True):
            self.submit(url)
        self.assertCountEqual([m.to[0] for m in mail.outbox], [self.owner.email, self.admin.email])
        self.assertTrue(all(url in m.body and not m.attachments for m in mail.outbox))
        inbox = reverse("core:notifications")
        self.assertContains(self.client.get(inbox), "Payment proof received")
        admin_notice = BillingNotice.objects.get(recipient=self.admin)
        link = reverse("core:open_notice", args=[admin_notice.pk])
        self.assertEqual(self.client.post(link).status_code, 404)
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(link), url)
        admin_notice.refresh_from_db()
        self.assertTrue(admin_notice.read_at)
        pay = SubscriptionPayment.objects.get()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(url, {"operation": "reject", "payment": pay.pk, "reason": "Check transfer"})
        self.assertIn("rejected", mail.outbox[-1].subject)
        self.assertEqual(mail.outbox[-1].to, [self.owner.email])
        self.submit(url, reference="updated")
        self.client.force_login(self.admin)
        pay = SubscriptionPayment.objects.get(reviewed_at=None)
        with self.captureOnCommitCallbacks(execute=True):
            data = {"operation": "approve", "payment": pay.pk, "verified": "on"}
            self.client.post(url, data)
            self.client.post(url, data)
        self.assertEqual(len(mail.outbox), 4)
        self.assertIn("Payment verified", mail.outbox[-1].subject)
        self.assertIn("ends on", mail.outbox[-1].body)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(inbox), "Harbor Market")
        self.business.is_active = False
        self.business.save()
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(inbox), "Harbor Market")

    def test_direct_payment_email_failure_keeps_notification(self):
        from apps.core.models import BillingNotice
        url = self.issue()
        with patch("apps.core.notices.send_branded_email", side_effect=OSError), self.assertLogs("django.test", "ERROR"):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(url, {"operation": "submit", "method": "cash", "amount": 999,
                                       "verified": "on", "reference": "receipt-1"})
        self.assertEqual(BillingNotice.objects.get(recipient=self.owner).title, "Payment verified")
        self.assertEqual(BillingStatement.objects.get().status, "paid")

    def test_verified_renewal_preserves_explicit_module_suspension(self):
        from apps.core.entitlements import module_status
        key = "aes.retail.catalog"
        self.sub.suspended_modules.add(key)
        url = self.issue()
        self.assertEqual(self.submit(url).status_code, 302)
        payment = SubscriptionPayment.objects.get()
        self.client.force_login(self.admin)
        self.client.post(url, {"operation": "approve", "payment": payment.pk, "verified": "on"})
        self.assertEqual(BillingStatement.objects.get().status, "paid")
        expected = next_end(self.sub.ends_at, "monthly")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.ends_at, expected)
        self.assertTrue(self.sub.is_active)
        self.assertEqual(list(self.sub.suspended_modules.values_list("pk", flat=True)), [key])
        status = module_status(business_id=self.business.pk, key=key)
        self.assertFalse(status.entitled)
        self.assertEqual(status.reason, "suspended")
