"""Isolated browser smoke checks; never use real customer data."""
import os
from contextlib import contextmanager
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

    @contextmanager
    def traced_page(self, browser, name, width, height, state=None):
        context = browser.new_context(viewport={"width": width, "height": height}, storage_state=state)
        errors = []
        try:
            context.tracing.start(screenshots=True, snapshots=True)
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            yield page
            self.assertFalse(errors, f"JavaScript errors on {name} at {width}px: {errors}")
        except Exception:
            folder = Path("browser-test-artifacts")
            folder.mkdir(exist_ok=True)
            context.tracing.stop(path=str(folder / f"{name}-{width}.zip"))
            raise
        else:
            context.tracing.stop()
        finally:
            context.close()

    def test_login_and_platform_navigation_desktop_and_mobile(self):
        from apps.accounts.business_access import add_business_administrator, create_business_entity

        owner = get_user_model().objects.get(username="browseradmin")
        entity = create_business_entity(owner=owner, code="R01", registered_name="Sample Retail")
        delegate = get_user_model().objects.create_user(username="delegate", email="delegate@example.test")
        add_business_administrator(actor=owner, business_entity=entity, user=delegate)

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=os.environ.get('BROWSER_HEADED') != '1',
                slow_mo=int(os.environ.get('BROWSER_SLOW_MS', '0')),
            )
            try:
                for width, height in [(1440, 900), (768, 1024), (390, 844)]:
                    with self.subTest(width=width):
                        with self.traced_page(browser, "smoke", width, height) as page:
                            page.goto(self.live_server_url + reverse("accounts:login"), wait_until="domcontentloaded")
                            self.capture_ui(page, "login", width)
                            page.get_by_label("Username").fill("browseradmin")
                            page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                            page.get_by_role("button", name="Log in").click()
                            expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                            self.capture_ui(page, "dashboard", width)
                            page.goto(self.live_server_url + reverse("accounts:user_list"), wait_until="domcontentloaded")
                            expect(page.get_by_text("browseradmin", exact=True).first).to_be_attached()
                            row = page.get_by_role("row").filter(has_text="@delegate")
                            expect(row).to_contain_text("Business Administrator")
                            expect(row).to_contain_text("Sample Retail")
                            expect(row).to_contain_text("Permissions pending")
                            expect(row).not_to_contain_text("No role")
                            self.capture_ui(page, "platform-users", width)

            finally:
                browser.close()

    def capture_ui(self, page, name, width):
        """Collect synthetic-data evidence and objective layout diagnostics."""
        import json
        folder = Path("browser-test-artifacts")
        folder.mkdir(exist_ok=True)
        page.screenshot(path=str(folder / f"{name}-{width}.png"), full_page=True, timeout=10000)
        metrics = page.evaluate("""() => ({
            viewport: document.documentElement.clientWidth,
            documentWidth: document.documentElement.scrollWidth,
            brokenImages: Array.from(document.images)
                .filter(img => img.complete && img.naturalWidth === 0 && img.getAttribute('src'))
                .map(img => img.getAttribute('src')),
            unlabeledInputs: Array.from(document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), select, textarea'))
                .filter(el => el.getClientRects().length && !el.labels?.length &&
                    !el.getAttribute('aria-label') && !el.getAttribute('aria-labelledby'))
                .map(el => el.id || el.name || el.tagName)
        })""")
        metrics["horizontalOverflow"] = max(0, metrics["documentWidth"] - metrics["viewport"])
        (folder / f"{name}-{width}.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            overflow = metrics["horizontalOverflow"]
            broken = len(metrics["brokenImages"])
            labels = len(metrics["unlabeledInputs"])
            status = "Review" if overflow or broken or labels else "OK"
            with open(summary, "a", encoding="utf-8") as report:
                print(f"- **{status}** {name} ({width}px) — overflow {overflow}px, "
                      f"{broken} broken images, {labels} unlabeled controls", file=report)
        print(f"UI review {name} ({width}px): {json.dumps(metrics)}")

    def test_pending_personnel_branch_workflow(self):
        from apps.accounts.business_access import create_business_entity
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.stores.models import Store

        owner = get_user_model().objects.get(username="browseradmin")
        entity = create_business_entity(owner=owner, code="UIA", registered_name="UI Test Business")
        branch = Store.objects.create(name="Main test branch", code="UIA1", business_entity=entity)
        membership = provision_staff_account(
            actor=owner, business_entity=entity, username="pendingbrowser",
            email="pending@example.test", role="Cashier", employee_id="UI001",
        )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=os.environ.get("BROWSER_HEADED") != "1",
                slow_mo=int(os.environ.get("BROWSER_SLOW_MS", "0")),
            )
            try:
                state = None
                for width, height in [(1440, 900), (768, 1024), (390, 844)]:
                    with self.subTest(width=width):
                        with self.traced_page(browser, "personnel", width, height, state) as page:
                            if state is None:
                                page.goto(self.live_server_url + reverse("accounts:login"))
                                page.get_by_label("Username").fill("browseradmin")
                                page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                                page.get_by_role("button", name="Log in").click()
                                expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                                state = page.context.storage_state()
                            directory = reverse("accounts:business_user_list")
                            page.goto(f"{self.live_server_url}{directory}?business={entity.pk}")
                            tabs = page.get_by_role("navigation", name="Business user views")
                            expect(tabs.get_by_role("link", name="Directory")).to_have_attribute("aria-current", "page")
                            self.capture_ui(page, "business-users", width)
                            tabs.get_by_role("link", name="Administrators").click()
                            expect(page).to_have_url(self.live_server_url + reverse("stores:business_administrators", args=[entity.pk]))
                            page.get_by_role("link", name="Invite new administrator").click()
                            expect(page.get_by_label("New administrator’s email")).to_be_visible()
                            self.capture_ui(page, "invite-administrator", width)
                            page.get_by_role("link", name="Cancel", exact=True).click()
                            tabs.get_by_role("link", name="Personnel").click()
                            expect(page).to_have_url(self.live_server_url + reverse("accounts:personnel_list") + f"?business={entity.pk}")
                            row = page.get_by_role("row").filter(has_text="pendingbrowser")
                            row.get_by_role("link", name="Manage branches").click()
                            expect(page).to_have_url(self.live_server_url + reverse("accounts:personnel_branches", args=[membership.pk]))
                            expect(page.get_by_text("Configuration incomplete.", exact=False)).to_be_visible()
                            self.capture_ui(page, "personnel-branches-pending", width)
                            page.get_by_role("button", name="Assign", exact=True).click()
                            expect(page.get_by_text("Configuration complete.", exact=False)).to_be_visible()
                            expect(page.get_by_text("Primary", exact=True)).to_be_visible()
                            self.capture_ui(page, "personnel-branches-ready", width)
                            page.get_by_role("button", name="Remove", exact=True).click()
                            dialog = page.locator("#removeBranchModal")
                            expect(dialog).to_be_visible()
                            self.capture_ui(page, "personnel-branch-removal", width)
                            dialog.get_by_role("button", name="Cancel").click()
                            expect(dialog).not_to_be_visible()
                            page.get_by_role("button", name="Remove", exact=True).click()
                            dialog.get_by_role("button", name="Remove assignment").click()
                            expect(page.get_by_text("Configuration incomplete.", exact=False)).to_be_visible()
                            expect(page.get_by_text("Disabled login and unusable password", exact=False)).to_be_visible()

            finally:
                browser.close()
        # Verify persisted credentials after Playwright has stopped its event loop.
        membership.user.refresh_from_db()
        self.assertFalse(membership.user.is_active)
        self.assertFalse(membership.user.has_usable_password())

    def test_appearance_preferences_in_browser(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=os.environ.get("BROWSER_HEADED") != "1")
            try:
                with self.traced_page(browser, "appearance", 1440, 900) as page:
                    page.goto(self.live_server_url + reverse("accounts:login"))
                    page.get_by_label("Username").fill("browseradmin")
                    page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                    page.get_by_role("button", name="Log in").click()
                    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                    page.goto(self.live_server_url + reverse("accounts:appearance"))
                    for palette, background in (("signature", "rgb(241, 245, 249)"), ("modern", "rgb(248, 250, 252)"), ("emerald", "rgb(240, 253, 244)"), ("purple", "rgb(250, 245, 255)"), ("slate", "rgb(226, 232, 240)")):
                        page.get_by_label("Color palette").select_option(palette)
                        expect(page.locator("body")).to_have_css("background-color", background)
                        menu_colors = {
                            "signature": "rgb(239, 246, 255)", "modern": "rgb(240, 249, 255)",
                            "emerald": "rgb(236, 253, 245)", "purple": "rgb(245, 243, 255)",
                            "slate": "rgb(248, 250, 252)",
                        }
                        expect(page.locator("#sidebar")).to_have_css("background-color", menu_colors[palette])
                    page.get_by_label("Color palette").select_option("emerald")
                    page.get_by_label("Display mode").select_option("dark")
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "dark")
                    page.get_by_role("button", name="Save preferences").click()
                    expect(page.locator("html")).to_have_attribute("data-palette", "emerald")
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "dark")
                    expect(page.locator("body")).to_have_css("background-color", "rgb(24, 25, 27)")
                    expect(page.locator(".sidebar")).to_have_css("background-color", "rgb(36, 37, 38)")
                    self.capture_ui(page, "appearance-dark", 1440)
                    page.get_by_role("button", name="Switch to light mode").click()
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "light")
                    page.reload()
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "light")
                    expect(page.locator(".sidebar")).to_have_css("background-color", "rgb(236, 253, 245)")
                    expect(page.locator("html")).to_have_attribute("data-palette", "emerald")
                    page.emulate_media(color_scheme="dark")
                    page.get_by_label("Display mode").select_option("system")
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "dark")
                    page.emulate_media(color_scheme="light")
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "light")
                    page.get_by_role("button", name="Restore default").click()
                    expect(page.locator("html")).to_have_attribute("data-palette", "signature")
                    expect(page.locator("html")).to_have_attribute("data-bs-theme", "light")
            finally:
                browser.close()


    def test_bulk_position_picker(self):
        from apps.accounts.business_access import create_business_entity
        from apps.accounts.staff_onboarding import provision_staff_account
        from apps.organization.services import create_position

        owner = get_user_model().objects.get(username="browseradmin")
        entity = create_business_entity(owner=owner, code="BUL", registered_name="Sample Retail")
        args = dict(actor=owner, business_entity=entity)
        position = create_position(**args, code="desk", title="Desk assistant")
        names = [("Ana", "Cruz"), ("Marco", "Reyes"), ("Bea", "Garcia"),
                 ("Daniel", "Santos"), ("Lea", "Torres"), ("Rico", "Vega")]
        for i, (first, last) in enumerate(names):
            provision_staff_account(**args, username=f"{first.lower()}.{last.lower()}",
                                    email=f"picker{i}@example.com", first_name=first,
                                    last_name=last, employee_id=f"PK00{i}", role="Cashier")

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=os.environ.get("BROWSER_HEADED") != "1")
            try:
                with self.traced_page(browser, "bulk-position", 390, 844) as page:
                    page.goto(self.live_server_url + reverse("accounts:login"), wait_until="domcontentloaded")
                    page.get_by_label("Username").fill("browseradmin")
                    page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                    page.get_by_role("button", name="Log in").click()
                    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                    directory = reverse("organization:personnel", args=[entity.pk])
                    page.goto(self.live_server_url + directory, wait_until="domcontentloaded")
                    menu = page.locator("#sidebar")
                    active = menu.locator('[aria-current="page"]')
                    expect(active).to_have_text("Organization Management")
                    expect(menu.locator("details[open] summary")).to_have_text("Administration")
                    expect(menu.locator("a", has_text="POS Terminal")).to_have_css(
                        "background-color", "rgba(0, 0, 0, 0)")
                    for width in (390, 768, 1440):
                        page.set_viewport_size({"width": width, "height": 900})
                        expect(menu).to_have_css("background-color", "rgb(239, 246, 255)")
                        expect(active).to_have_css("background-color", "rgb(219, 234, 254)")
                        expect(page.locator("thead th").first).to_have_css("background-color", "rgb(219, 234, 254)")
                        if width < 992:
                            page.locator("#sidebarToggle").click()
                        expect(menu).to_be_in_viewport(ratio=0.99)
                        page.evaluate("""async () => {
                            await document.fonts.ready;
                            await Promise.all(document.getAnimations()
                                .filter(a => a instanceof CSSTransition)
                                .map(a => a.finished.catch(() => {})));
                        }""")
                        self.assertTrue(menu.evaluate("el => el.scrollWidth <= el.clientWidth"))
                        self.capture_ui(page, "workspace-menu", width)
                        search = menu.locator("#menuSearch")
                        search.fill("payment proofs")
                        expect(menu.locator("a.nav-link:visible")).to_have_count(1)
                        search.fill("unmatched query")
                        expect(menu.locator("#menuEmpty")).to_be_visible()
                        search.press("Escape")
                        expect(active).to_be_visible()
                        if width < 992:
                            search.press("Escape")
                            expect(menu).not_to_be_in_viewport()
                            self.capture_ui(page, "personnel-directory", width)
                            self.assertTrue(page.locator(".workspace-panel .table-responsive").evaluate(
                                "el => el.scrollWidth <= el.clientWidth"))
                            if width == 390:
                                action = page.get_by_role("link", name="Appointments for Ana Cruz")
                                self.assertGreaterEqual(action.bounding_box()["width"], 44)
                    page.locator("#sidebarToggle").click()
                    expect(menu).to_have_css("width", "74px")
                    menu.locator('[data-group="sales"] summary').click()
                    expect(menu).to_have_css("width", "260px")
                    page.wait_for_function("localStorage.getItem('menuGroups:' + document.querySelector('#sidebar nav').dataset.user)?.includes('sales')")
                    page.reload(wait_until="domcontentloaded")
                    expect(menu.locator('[data-group="sales"]')).to_have_attribute("open", "")
                    menu.locator('[data-group="sales"] summary').click()
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.goto(self.live_server_url + reverse("organization:bulk_position",
                              args=[entity.pk, position.pk]), wait_until="domcontentloaded")
                    page.get_by_role("checkbox", name="PK000").check()
                    page.locator("#batchSearch").fill("PK001")
                    expect(page.locator("#batchStatus")).to_have_text("Page 1 of 1")
                    expect(page.locator("#batchChoices")).not_to_contain_text("PK000")
                    page.get_by_role("checkbox", name="PK001").check()
                    expect(page.locator("#batchCount")).to_contain_text("2 selected")
                    expect(page.locator("#batchSelected .ap-avatar")).to_have_count(2)
                    page.get_by_role("button", name="@ana.cruz").click()
                    expect(page.locator("#batchCount")).to_have_text("1 selected")
                    page.locator("#batchSearch").fill("")
                    page.get_by_role("checkbox", name="PK000").check()
                    expect(page.locator("#batchCount")).to_have_text("2 selected")
                    for width in (1440, 390):
                        page.set_viewport_size({"width": width, "height": 844})
                        page.evaluate("""async () => {
                            await document.fonts.ready;
                            document.querySelector('.main').getBoundingClientRect();
                            await Promise.all(document.getAnimations()
                                .filter(a => a instanceof CSSTransition)
                                .map(a => a.finished.catch(() => {})));
                        }""")
                        if width == 390:
                            self.assertGreaterEqual(page.locator(".ap-grid").bounding_box()["width"], 340)
                        self.capture_ui(page, "bulk-picker", width)
                        self.assertTrue(page.evaluate(
                            "document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"
                        ))
                        panels = page.locator(".ap-grid > section")
                        left, right = (panels.nth(i).bounding_box() for i in range(2))
                        if width == 1440:
                            self.assertGreater(right["x"], left["x"] + left["width"] - 1)
                        else:
                            self.assertGreater(right["y"], left["y"] + left["height"] - 1)
                    page.locator("#batchReview").click()
                    expect(page.locator("tbody")).to_contain_text("PK000")
                    expect(page.locator("tbody")).to_contain_text("PK001")
                    self.capture_ui(page, "bulk-review", 390)
                    page.get_by_role("button", name="Confirm assignments").click()
                    expect(page).to_have_url(self.live_server_url + reverse(
                        "organization:position_personnel", args=[entity.pk, position.pk]))
            finally:
                browser.close()
