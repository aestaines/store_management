"""Isolated browser smoke checks; never use real customer data."""
import os
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.urls import reverse
from django.conf import settings
from playwright.sync_api import sync_playwright, expect


class BrowserSmokeTests(StaticLiveServerTestCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(settings.DATABASES['default']['ENGINE'], 'django.db.backends.sqlite3')
        get_user_model().objects.create_superuser(
            username="browseradmin", email="browser@example.test",
            password="Browser-Test-Only!42",
        )

    def test_login_and_platform_navigation_desktop_and_mobile(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=os.environ.get('BROWSER_HEADED') != '1',
                slow_mo=int(os.environ.get('BROWSER_SLOW_MS', '0')),
            )
            try:
                for width, height in [(1440, 900), (390, 844)]:
                    with self.subTest(width=width):
                        context = browser.new_context(viewport={"width": width, "height": height})
                        page = context.new_page()
                        try:
                            page.goto(self.live_server_url + reverse("accounts:login"), wait_until="domcontentloaded")
                            page.get_by_label("Username").fill("browseradmin")
                            page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                            page.get_by_role("button", name="Log in").click()
                            expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                            page.goto(self.live_server_url + reverse("accounts:user_list"), wait_until="domcontentloaded")
                            expect(page.get_by_text("browseradmin", exact=True).first).to_be_attached()
                        except Exception:
                            folder = Path("browser-test-artifacts")
                            folder.mkdir(exist_ok=True)
                            page.screenshot(path=str(folder / f"smoke-{width}.png"), full_page=True, timeout=5000)
                            raise
                        finally:
                            context.close()
            finally:
                browser.close()
