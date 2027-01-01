"""Responsive treasury navigation with an entitled business owner."""
import os

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings, skipUnlessDBFeature
from django.urls import reverse
from playwright.sync_api import expect, sync_playwright

from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.treasury.models import FundAccount, FundEntry


@override_settings(**FULL_WORKSPACE)
@skipUnlessDBFeature("has_select_for_update")
class TreasuryBrowserTests(StaticLiveServerTestCase):
    def test_owner_tabs_and_funding_workflow(self):
        owner, business, branch, _ = full_workspace()
        cash = FundAccount.objects.create(store=branch, name="Main safe", kind="cash")
        FundAccount.objects.create(store=branch, name="Main bank", kind="bank")
        self.client.force_login(owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": branch.pk})
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        url = self.live_server_url + reverse("treasury:index")

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=os.environ.get("BROWSER_HEADED") != "1",
                executable_path=os.environ.get("BROWSER_CHROMIUM_PATH") or None,
            )
            try:
                for width, height in ((1440, 900), (390, 844)):
                    with self.subTest(width=width):
                        context = browser.new_context(viewport={"width": width, "height": height})
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie,
                                              "url": self.live_server_url}])
                        page = context.new_page()
                        page.set_default_timeout(10000)
                        page.goto(url, wait_until="domcontentloaded")
                        nav = page.get_by_role("navigation", name="Treasury navigation")
                        expect(nav.get_by_role("link")).to_have_count(8)
                        expect(nav.get_by_role("link", name="Overview")).to_have_attribute("aria-current", "page")
                        expect(page.get_by_text("Available in this branch")).to_be_visible()
                        expect(page.get_by_role("heading", name="Record external funds")).to_have_count(0)

                        for label, tab, heading in (
                            ("Accounts", "accounts", "Create account"),
                            ("Funding", "funding", "Record external funds"),
                            ("Transfers", "transfers", "Transfer funds"),
                            ("Collections & deposits", "imports", "Import matched bank deposit"),
                            ("Reconciliation", "reconciliation", "Reconciliation history"),
                            ("Transactions", "ledger", "Fund ledger"),
                            ("Expense requests", "expenses", "Request history"),
                        ):
                            link = nav.get_by_role("link", name=label, exact=True)
                            link.click()
                            target = self.live_server_url + reverse("treasury:expense_list") if tab == "expenses" else url + "?tab=" + tab
                            expect(page).to_have_url(target)
                            expect(link).to_have_attribute("aria-current", "page")
                            expect(page.get_by_role("heading", name=heading, exact=True)).to_be_visible()
                            if tab != "accounts":
                                expect(page.get_by_role("heading", name="Create account", exact=True)).to_have_count(0)
                            if tab == "funding" and width == 1440:
                                page.get_by_label("Destination account").select_option(str(cash.pk))
                                page.get_by_label("Funding source").select_option("capital")
                                page.get_by_label("Amount").fill("500.00")
                                page.get_by_label("Reference").fill("Browser funding check")
                                page.get_by_role("button", name="Record funding").click()
                                expect(page).to_have_url(url + "?tab=funding")
                                expect(page.get_by_text("Transaction recorded.", exact=True)).to_be_visible()
                            if tab == "ledger":
                                page.get_by_role("searchbox", name="Search transactions").fill("Browser funding")
                                page.get_by_role("button", name="Apply filters").click()
                                expect(page.get_by_text("Browser funding check", exact=True)).to_be_visible()
                        context.close()
            finally:
                browser.close()
        self.assertEqual(FundEntry.objects.filter(reference="Browser funding check").count(), 1)
