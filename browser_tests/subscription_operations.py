"""Optional live MySQL browser acceptance of the owner and administrator upgrade screens."""
import os
from datetime import timedelta
from io import BytesIO

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.core.billing import next_end
from apps.core.models import BillingStatement, BusinessSubscription, SubscriptionPlan
from apps.core.registry import synchronize


@override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
@skipUnlessDBFeature("has_select_for_update")
class SubscriptionOperationsBrowserTests(StaticLiveServerTestCase):
    def session_cookie(self, user, business=None):
        client = Client()
        client.force_login(user)
        if business:
            client.post(reverse("stores:business_workspace_select"), {"business": business.pk})
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def browser_context(self, browser, cookie, width):
        context = browser.new_context(viewport={"width": width, "height": 920}, reduced_motion="reduce")
        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie, "url": self.live_server_url}])
        return context

    def test_owner_mobile_request_admin_desktop_verification(self):
        synchronize(dry_run=False)
        owner = User.objects.create_user("browser-owner", email="owner@example.test")
        admin = User.objects.create_superuser("browser-admin", "admin@example.test", "Browser-Test-Only!42")
        business = create_business_entity(owner=owner, code="UIMART", registered_name="UI Market")
        base = SubscriptionPlan.objects.create(code="standard", version=1, price=1000, cycle="monthly")
        base.modules.add("aes.retail.catalog")
        target = SubscriptionPlan.objects.create(code="ultimate", version=2, price=2000, cycle="monthly", is_public=True)
        target.modules.add("aes.retail.catalog", "aes.retail.customers")
        start = timezone.now() - timedelta(days=10)
        sub = BusinessSubscription.objects.create(business=business, plan=base, starts_at=start,
                                                  ends_at=next_end(start, "monthly"))
        from apps.core.adjustments import calculate
        sub.refresh_from_db()
        target.refresh_from_db()
        amount = calculate(sub, target, timezone.localdate())["amount"]
        owner_cookie = self.session_cookie(owner, business)
        admin_cookie = self.session_cookie(admin)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=os.environ.get("BROWSER_HEADED") != "1",
                                                 executable_path=os.environ.get("BROWSER_CHROMIUM_PATH") or None)
            owner_ctx = self.browser_context(browser, owner_cookie, 390)
            admin_ctx = self.browser_context(browser, admin_cookie, 1440)
            try:
                my = self.live_server_url + reverse("core:my_subscription")
                ops = self.live_server_url + reverse("core:subscriptions")
                owner_page = owner_ctx.new_page()
                admin_page = admin_ctx.new_page()
                errors = []
                for page in (owner_page, admin_page):
                    page.set_default_timeout(10000)
                    page.on("pageerror", lambda e: errors.append(str(e)))
                owner_page.goto(my)
                owner_page.get_by_role("link", name="Compare plans & manage subscription").click()
                owner_page.get_by_role("button", name="Request upgrade").click()
                dialog = owner_page.locator("#confirmModal")
                if dialog.is_visible():
                    dialog.locator("#confirmOk").click()
                expect(owner_page.get_by_text("Awaiting administrator review. No payment is due yet.")).to_be_visible()
                admin_page.goto(ops)
                expect(admin_page.get_by_role("heading", name="Subscription Operations Center")).to_be_visible()
                admin_page.get_by_role("link", name="Review requests", exact=False).click()
                admin_page.get_by_role("link", name="Preview prorated charge").click()
                admin_page.get_by_label("Payment due").fill(timezone.localdate().isoformat())
                admin_page.get_by_label("Payment instructions for the owner").fill("Transfer the approved upgrade amount.")
                admin_page.get_by_role("button", name="Review statement").click()
                admin_page.get_by_role("button", name="Issue upgrade statement").click()
                bill_id = int(admin_page.url.rstrip("/").rsplit("/", 1)[-1])
                expect(admin_page.get_by_role("heading", name=f"Billing statement #{bill_id}")).to_be_visible()
                owner_page.goto(my)
                owner_page.get_by_role("link", name="View statement / Submit payment").click()
                owner_page.get_by_label("Method").select_option("gcash")
                owner_page.get_by_label("Transaction or receipt reference").fill("BROWSER-UPGRADE-001")
                owner_page.get_by_label("Amount paid (PHP)").fill(amount)
                data = BytesIO()
                Image.new("RGB", (10, 10)).save(data, "PNG")
                owner_page.get_by_label("Payment proof (JPEG, PNG or WebP, up to 5 MB)").set_input_files({
                    "name": "proof.png", "mimeType": "image/png", "buffer": data.getvalue(),
                })
                owner_page.get_by_role("button", name="Submit for verification").click()
                expect(owner_page.get_by_text("Payment submitted for verification. No further payment is needed while it is under review.")).to_be_visible()
                admin_page.goto(ops)
                admin_page.get_by_role("link", name="Verify", exact=True).click()
                admin_page.get_by_text("I verified the amount and reference in the receiving account.").click()
                admin_page.get_by_role("button", name="Approve and upgrade").click()
                expect(admin_page.get_by_text("Payment verified. Upgrade applied.")).to_be_visible()
                owner_page.goto(my)
                expect(owner_page.get_by_text("ultimate · v2 · ₱2,000.00 · Monthly", exact=True)).to_be_visible()
                self.assertFalse(errors)
            finally:
                owner_ctx.close()
                admin_ctx.close()
                browser.close()

        sub.refresh_from_db()
        bill = BillingStatement.objects.get(subscription=sub)
        self.assertEqual(bill.status, "paid")
        self.assertEqual(sub.plan_id, target.pk)
        self.assertEqual(sub.ends_at, next_end(start, "monthly"))
