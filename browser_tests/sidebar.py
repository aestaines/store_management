"""Optional full-capability business-owner sidebar browser acceptance on MySQL."""
import os
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.conf import settings
from django.test import override_settings, skipUnlessDBFeature
from django.urls import reverse
from playwright.sync_api import sync_playwright, expect

from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace


@override_settings(**FULL_WORKSPACE)
@skipUnlessDBFeature("has_select_for_update")
class FullOwnerSidebarBrowserTests(StaticLiveServerTestCase):
    def test_owner_sidebar_search_disclosures_and_mobile(self):
        owner, business, branch, _ = full_workspace()
        self.client.force_login(owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": branch.pk})
        cookie = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        url = self.live_server_url + reverse("stores:store_management")
        folder = Path("browser-test-artifacts")
        folder.mkdir(exist_ok=True)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=os.environ.get("BROWSER_HEADED") != "1",
                executable_path=os.environ.get("BROWSER_CHROMIUM_PATH") or None,
            )
            try:
                for width, height in ((1440, 1000), (390, 844)):
                    with self.subTest(width=width):
                        context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
                        context.add_cookies([{"name": settings.SESSION_COOKIE_NAME, "value": cookie,
                                              "url": self.live_server_url}])
                        page = context.new_page()
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.goto(url, wait_until="domcontentloaded")
                        nav = page.get_by_role("navigation", name="Main navigation")
                        sidebar = page.locator("#sidebar")
                        if width < 992:
                            page.get_by_role("button", name="Toggle menu").click()
                        query = sidebar.get_by_role("searchbox", name="Search menu")
                        expect(query).to_be_visible()
                        expect(nav.locator("[data-sidebar-group]")).not_to_have_count(0)
                        self.assertGreaterEqual(nav.locator("[data-sidebar-link]").count(), 25)
                        self.assertEqual(nav.locator('[data-menu-label="Module Management"]').count(), 0)
                        inventory = nav.locator('[data-menu-label="Inventory"]')
                        inventory.locator("summary").click()
                        expect(nav.get_by_role("link", name="Stock overview", exact=True)).to_be_visible()
                        if width >= 992:
                            sidebar.screenshot(path=str(folder / "owner-sidebar-desktop.png"), timeout=15000)
                            inventory.locator("summary").click()
                            sidebar.screenshot(path=str(folder / "owner-sidebar-all-groups.png"), timeout=15000)
                            inventory.locator("summary").click()
                        query.fill("stock movements")
                        expect(nav.get_by_role("link", name="Stock movements", exact=True)).to_be_visible()
                        expect(nav.get_by_role("link", name="POS Terminal", exact=True)).to_have_count(0)
                        if width >= 992:
                            sidebar.screenshot(path=str(folder / "owner-sidebar-search.png"), timeout=15000)
                        else:
                            sidebar.screenshot(path=str(folder / "owner-sidebar-mobile.png"), timeout=15000)
                        query.fill("no-such-menu-123")
                        expect(sidebar.get_by_text("No matching menu items")).to_be_visible()
                        query.press("Escape")
                        expect(query).to_have_value("")
                        expect(inventory).to_have_attribute("open", "")
                        page.reload(wait_until="domcontentloaded")
                        if width < 992:
                            page.get_by_role("button", name="Toggle menu").click()
                        expect(inventory).to_have_attribute("open", "")
                        query.fill("stock movements")
                        query.press("ArrowDown")
                        expect(nav.get_by_role("link", name="Stock movements", exact=True)).to_be_focused()
                        nav.get_by_role("link", name="Stock movements", exact=True).click()
                        expect(page).to_have_url(self.live_server_url + reverse("inventory:movement_list"))
                        if width < 992:
                            page.get_by_role("button", name="Toggle menu").click()
                        expect(inventory).to_have_attribute("open", "")
                        expect(nav.get_by_role("link", name="Stock movements", exact=True)).to_have_attribute("aria-current", "page")
                        if width >= 992:
                            page.get_by_role("button", name="Toggle menu").click()
                            expect(query).not_to_be_visible()
                            sidebar.get_by_role("button", name="Search menu", exact=True).click()
                            expect(query).to_be_focused()
                            page.goto(self.live_server_url + reverse("stores:business_workspace_home"), wait_until="domcontentloaded")
                            business_group = nav.locator('[data-menu-label="Business"]')
                            if not business_group.evaluate("(el) => el.open"):
                                business_group.locator("summary").click()
                            sidebar.screenshot(path=str(folder / "owner-sidebar-business.png"), timeout=15000)
                        self.assertFalse(errors)
                        context.close()
            finally:
                browser.close()
