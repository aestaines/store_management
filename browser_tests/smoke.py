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
                            page.goto(self.live_server_url + reverse("stores:settings"))
                            expect(page.get_by_role("navigation", name="Breadcrumb")).to_be_visible()
                            expect(page.locator(".workspace-banner h1")).to_have_text("Settings")
                            for tab in ("business", "branches", "terminals", "warehouses"):
                                page.locator(f"#tab-{tab}").click()
                                panel = page.locator(f"#registration-{tab}")
                                expect(panel.locator(".org-toolbar")).to_be_visible()
                                expect(panel.locator(".org-table")).to_be_visible()
                                expect(panel.get_by_label("Records per page")).to_be_visible()
                            panel.get_by_role("searchbox").fill("Stockroom")
                            panel.get_by_role("button", name="Apply filters").click()
                            expect(page.locator("#tab-warehouses")).to_have_attribute("aria-selected", "true")
                            expect(panel.get_by_role("searchbox")).to_have_value("Stockroom")
                            self.capture_ui(page, "settings-warehouses", width)


            finally:
                browser.close()

    def test_searchable_sidebar_preserves_authorized_platform_links(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=os.environ.get("BROWSER_HEADED") != "1")
            try:
                with self.traced_page(browser, "sidebar", 1440, 900) as page:
                    page.goto(self.live_server_url + reverse("accounts:login"))
                    page.get_by_label("Username").fill("browseradmin")
                    page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                    page.get_by_role("button", name="Log in").click()
                    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                    nav = page.get_by_role("navigation", name="Main navigation")
                    sidebar = page.locator("#sidebar")
                    search = sidebar.get_by_role("searchbox", name="Search menu")
                    expect(search).to_be_visible()
                    admin = nav.locator('[data-menu-label="Administration"]')
                    admin.locator("summary").click()
                    expect(nav.get_by_role("link", name="Settings", exact=True)).to_be_visible()
                    search.fill("Platform Users")
                    expect(nav.get_by_role("link", name="Platform Users", exact=True)).to_be_visible()
                    expect(nav.get_by_role("link", name="Settings", exact=True)).to_have_count(0)
                    search.fill("not-an-authorized-destination")
                    expect(sidebar.get_by_text("No matching menu items")).to_be_visible()
                    sidebar.get_by_role("button", name="Clear menu search").click()
                    expect(search).to_have_value("")
                    expect(admin).to_have_attribute("open", "")
                    page.reload()
                    expect(admin).to_have_attribute("open", "")
                    page.get_by_role("button", name="Toggle menu").click()
                    expect(search).not_to_be_visible()
                    sidebar.get_by_role("button", name="Search menu", exact=True).click()
                    expect(search).to_be_focused()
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
                    expect(page.locator(".sidebar")).to_have_css("background-color", "rgb(6, 78, 59)")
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
        for i in range(12):
            provision_staff_account(**args, username=f"picker{i}", email=f"picker{i}@example.com",
                                    employee_id=f"PK{i:03}", role="Cashier")

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=os.environ.get("BROWSER_HEADED") != "1")
            try:
                with self.traced_page(browser, "bulk-position", 390, 844) as page:
                    page.goto(self.live_server_url + reverse("accounts:login"), wait_until="domcontentloaded")
                    page.get_by_label("Username").fill("browseradmin")
                    page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                    page.get_by_role("button", name="Log in").click()
                    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                    page.goto(self.live_server_url + reverse("organization:bulk_position",
                              args=[entity.pk, position.pk]), wait_until="domcontentloaded")
                    page.get_by_role("checkbox", name="PK000").check()
                    page.get_by_role("button", name="Next page").click()
                    expect(page.locator("#batchStatus")).to_have_text("Page 2 of 2")
                    expect(page.locator("#batchCount")).to_contain_text("1 selected")
                    page.locator("#batchFilter").select_option("active")
                    expect(page.locator("#batchChoices")).to_contain_text("No eligible personnel")
                    page.locator("#batchReset").click()
                    page.locator("#batchSearch").fill("PK001")
                    expect(page.locator("#batchStatus")).to_have_text("Page 1 of 1")
                    expect(page.locator("#batchChoices")).not_to_contain_text("PK000")
                    page.get_by_role("checkbox", name="PK001").check()
                    expect(page.locator("#batchCount")).to_contain_text("2 selected")
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 390)
                    self.capture_ui(page, "bulk-picker", 390)
                    page.locator("#batchReview").click()
                    expect(page.locator("tbody")).to_contain_text("PK000")
                    expect(page.locator("tbody")).to_contain_text("PK001")
                    self.capture_ui(page, "bulk-review", 390)
                    page.get_by_role("button", name="Confirm assignments").click()
                    expect(page).to_have_url(self.live_server_url + reverse(
                        "organization:position_personnel", args=[entity.pk, position.pk]))
            finally:
                browser.close()

    def test_search_business_and_select_owner_branch(self):
        from apps.stores.models import BusinessEntity, Store

        for i in range(30):
            entity = BusinessEntity.objects.create(code=f"R{i}", registered_name=f"Retail {i:02}")
        branch = Store.objects.create(code="MAIN", name="Main branch", business_entity=entity)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=os.environ.get("BROWSER_HEADED") != "1")
            try:
                with self.traced_page(browser, "business-search", 1280, 900) as page:
                    page.goto(self.live_server_url + reverse("accounts:login"))
                    page.get_by_label("Username").fill("browseradmin")
                    page.get_by_label("Password", exact=True).fill("Browser-Test-Only!42")
                    page.get_by_role("button", name="Log in").click()
                    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
                    for route in ("accounts:user_create", "stores:store_create"):
                        page.goto(self.live_server_url + reverse(route))
                        business = page.locator("#id_business_entity")
                        expect(business.locator("option")).to_have_count(26)
                        page.get_by_placeholder("Search business name or code").fill("Retail 29")
                        business.select_option(str(entity.pk))
                        if route == "accounts:user_create":
                            page.locator("#id_store").select_option(str(branch.pk))
                            page.locator("#id_role").select_option("Super Administrator")
                            expect(page.locator("#id_store")).to_be_hidden()
                            expect(business).to_have_value("")
            finally:
                browser.close()

    def test_unified_product_permissions(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.accounts.business_access import create_business_entity
        from apps.core.action_registry import CATALOG
        from apps.core.entitlements import deployment_catalog, required_modules
        from apps.core.models import (BusinessSubscription, CapabilityAction, ModuleResource,
                                      RegisteredPage, ResourceCapability, SubscriptionPlan)
        from apps.core.registry import synchronize
        from apps.organization.models import JobPosition

        owner = get_user_model().objects.create_user(username="catalog-owner", email="owner@example.test")
        business = create_business_entity(owner=owner, code="SHOP", registered_name="Shop")
        position = JobPosition.objects.create(business_entity=business, title="Sales Clerk", code="clerk")
        synchronize(dry_run=False)
        plan = SubscriptionPlan.objects.create(code="shop", version=1, display_name="Shop", is_active=True)
        plan.modules.set(required_modules(CATALOG, deployment_catalog()))
        BusinessSubscription.objects.create(business=business, plan=plan, is_active=True,
                                            starts_at=timezone.now() - timedelta(days=1))
        RegisteredPage.objects.update_or_create(key="catalog.products", defaults={
            "module_id": CATALOG, "label": "Products", "is_active": True,
        })
        resource, _ = ModuleResource.objects.get_or_create(
            module_id=CATALOG, code="products", defaults={"name": "Products"})
        for code in ("view", "update"):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
            ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
        self.client.force_login(owner)
        url = self.live_server_url + reverse("organization:position_pages", args=[business.pk, position.pk])
        cookie = {"name": settings.SESSION_COOKIE_NAME, "url": self.live_server_url,
                  "value": self.client.cookies[settings.SESSION_COOKIE_NAME].value}
        with self.settings(ERP_UNIFIED_PERMISSIONS_ENABLED=True, ERP_BUSINESS_WORKSPACE_ENABLED=False,
                           OTP_LOGIN_INTEGRATION_ENABLED=False, ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True):
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    with self.traced_page(browser, "unified-editor", 1280, 840) as page:
                        page.context.add_cookies([cookie])
                        page.goto(url)
                        switch = page.get_by_role("switch", name="Products page", exact=True)
                        view = page.locator('[id="pm-field-aes.retail.catalog.products.view"]')
                        edit = page.locator('[id="pm-field-aes.retail.catalog.products.update"]')
                        switch.click()
                        expect(view).to_be_checked()
                        edit.click()
                        page.locator("#pm-review").click()
                        with page.expect_navigation():
                            page.get_by_role("button", name="Confirm and save").click()
                        expect(switch).to_be_checked()
                        page.set_viewport_size({"width": 390, "height": 844})
                        page.locator('[id="pm-open-catalog.products"]').click()
                        expect(edit).to_be_checked()
                        switch.click()
                        page.locator("#pm-review").click()
                        expect(page.locator("#pm-body")).to_contain_text("allow → deny")
                        with page.expect_navigation():
                            page.get_by_role("button", name="Confirm and save").click()
                        expect(switch).not_to_be_checked()
                        switch.click()
                        expect(view).to_be_checked()
                        expect(edit).not_to_be_checked()
                finally:
                    browser.close()

    def test_table_icons_and_visible_action_labels(self):
        from django.template.loader import render_to_string
        root = Path(settings.BASE_DIR) / "static"
        markup = render_to_string("dashboard/_branch.html", {
            "store_links": [{"href": reverse("sales:pos")}], "dashboard_role": "Personnel",
            "activity_panels": [{"title": "My receipts", "bars": [("Today", 5, 100), ("Yesterday", 1, 20)],
                                 "route": "sales:sale_list", "link": "View transactions"}],
        })
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                with self.traced_page(browser, "dashboard-actions", 768, 1024) as page:
                    page.set_content('<html data-palette="signature" data-bs-theme="dark"><main>' + markup + """
                        <form><button class="btn">Save changes</button></form>
                        <a class="btn org-icon" title="Add product"><i class="fa-solid fa-plus"></i></a>
                        <table><tbody><tr><td><button class="btn">Edit</button></td></tr></tbody></table>
                        </main></html>""")
                    page.add_style_tag(path=str(root / "css/controls.css"))
                    # Simulate a loaded icon font without relying on the external CDN.
                    page.add_style_tag(content='.fa-solid::before { content: "+"; }')
                    page.evaluate("document.fonts.load = async () => [{}]")
                    page.add_script_tag(path=str(root / "js/controls.js"))
                    expect(page.locator("td .erp-action")).to_have_count(1)
                    expect(page.locator("[data-action-label='Add product']")).to_have_count(1)
                    expect(page.get_by_text("View transactions", exact=False)).to_be_visible()
                    for size in (390, 768, 1280):
                        page.set_viewport_size({"width":size, "height":844})
                        for label in ("Save changes", "Refresh", "Open POS"):
                            action = page.get_by_text(label, exact=True)
                            expect(action).to_be_visible()
                            self.assertGreater(action.evaluate("el => parseFloat(getComputedStyle(el).fontSize)"), 0)
                        self.assertEqual(page.locator("td .btn").evaluate("el => getComputedStyle(el).fontSize"), "0px")
                    page.evaluate("document.querySelector('form').insertAdjacentHTML('beforeend', '<button class=btn>Approve</button>')")
                    expect(page.locator("form .erp-action")).to_have_count(0)
            finally:
                browser.close()

    def test_thermal_receipt_widths_and_copies(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                with self.traced_page(browser, "thermal-paper", 390, 760) as page:
                    page.emulate_media(media="print")
                    for width in (57, 58, 80):
                        page.set_content('<div class="receipt"><table><tr><td>' + 'Coffee' * 20 +
                                         '</td><td class="r">₱123,456.78</td></tr></table></div>')
                        page.add_script_tag(path=str(settings.BASE_DIR / "static/js/receipt-printer.js"))
                        page.evaluate("width => receiptPrinter.layout(document, {receipt_format:'roll'+width, receipt_copies:2})", width)
                        copies = page.locator(".receipt")
                        self.assertEqual(copies.count(), 2)
                        for copy in copies.all():
                            self.assertAlmostEqual(copy.bounding_box()["width"], width * 96 / 25.4, delta=1)
                            self.assertTrue(copy.evaluate("el => el.scrollWidth <= el.clientWidth"))
            finally:
                browser.close()

    def test_checkout_print_returns_to_pos_only_for_new_sales(self):
        from django.template.loader import render_to_string
        from django.test import RequestFactory

        pos = self.live_server_url + reverse("sales:pos")
        receipt = self.live_server_url + reverse("sales:receipt", args=[1]) + "?print=1"
        request = RequestFactory().get(receipt)
        request.pos_revision = "test-workspace"
        html = render_to_string("sales/receipt.html", {
            "request": request, "sale": {"number": "TEST-001", "status": "completed"},
            "total_quantity": 1,
        })
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                with self.traced_page(browser, "receipt-return", 1280, 840) as page:
                    page.route("https://**", lambda route: route.abort())
                    page.route(lambda url: url.startswith(receipt), lambda route: route.fulfill(content_type="text/html", body=html))
                    page.route(pos, lambda route: route.fulfill(content_type="text/html", body="Fresh POS"))
                    page.add_init_script("window.print = () => { window.printRequested = true; }")
                    page.goto(receipt + "#pos-checkout")
                    self.assertTrue(page.evaluate("window.printRequested"))
                    expect(page.get_by_role("link", name="New sale")).to_be_visible()
                    with page.expect_navigation():
                        page.evaluate("window.dispatchEvent(new Event('afterprint'))")
                    expect(page).to_have_url(pos)
                    page.goto(receipt)
                    page.evaluate("window.dispatchEvent(new Event('afterprint'))")
                    expect(page).to_have_url(receipt)
                    page.get_by_role("link", name="New sale").click()
                    expect(page).to_have_url(pos)
            finally:
                browser.close()

    def test_approval_scope_controls_terminal_submission(self):
        from django.template.loader import render_to_string

        script = render_to_string("sales/_approval_terminal.html")
        controls = """
        <form id="approval-form">
          <select name="scope">
            <option value="taxpayer">Taxpayer</option><option value="branch">Branch</option>
            <option value="terminal">POS terminal</option>
          </select>
          <div data-terminal-field><span data-terminal-required hidden>*</span>
            <select name="terminal"><option value="">Choose</option><option value="12">POS 1</option></select>
          </div>
        </form>
        """
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for width in (390, 1280):
                with self.traced_page(browser, "approval-scope", width, 800) as page:
                    page.set_content(controls + script)
                    scope = page.locator("[name=scope]")
                    terminal = page.locator("[name=terminal]")
                    expect(terminal).to_be_hidden()
                    expect(terminal).to_be_disabled()
                    scope.select_option("terminal")
                    expect(terminal).to_be_visible()
                    self.assertFalse(page.evaluate("document.forms[0].checkValidity()"))
                    terminal.select_option("12")
                    page.evaluate("window.dispatchEvent(new Event('pageshow'))")
                    expect(terminal).to_have_value("12")
                    self.assertTrue(page.evaluate("document.forms[0].checkValidity()"))
                    scope.select_option("branch")
                    expect(terminal).to_be_hidden()
                    expect(terminal).to_be_disabled()
                    expect(terminal).to_have_value("")
                    self.assertFalse(page.evaluate("new FormData(document.forms[0]).has('terminal')"))
            browser.close()

    def test_catalog_category_and_expiry_controls(self):
        from django.template.loader import render_to_string

        script = render_to_string("catalog/_dependent_subcategories.html", {
            "category_map": {"3": "1", "4": "2"}, "expiry_categories": ["2"],
        })
        controls = """
        <select id="id_category"><option value="">Choose</option>
          <option value="1">Dry goods</option><option value="2">Dairy</option></select>
        <select id="id_subcategory"><option value="">Choose</option>
          <option value="3">Rice</option><option value="4">Milk</option></select>
        <input type="checkbox" id="id_track_expiry"><input type="checkbox" id="id_track_batches">
        """
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            with self.traced_page(browser, "category-selector", 390, 820) as page:
                page.set_content(controls + script)
                parent = page.locator("#id_category")
                child = page.locator("#id_subcategory")
                expect(child).to_be_disabled()
                parent.select_option("1")
                expect(child.locator("option")).to_have_text(["Choose", "Rice"])
                child.select_option("3")
                parent.select_option("2")
                expect(child).to_have_value("")
                expect(child.locator("option")).to_have_text(["Choose", "Milk"])
                expect(page.locator("#id_track_expiry")).to_be_checked()
                expect(page.locator("#id_track_batches")).to_be_checked()
                page.set_content(controls.replace("<select id", "<select multiple id") + script)
                parent.select_option(["1", "2"])
                child.select_option(["3", "4"])
                parent.select_option(["2"])
                expect(child).to_have_values(["4"])
            browser.close()

    def test_shared_confirmation_desktop_and_mobile(self):
        root = Path(settings.BASE_DIR)
        modal = (root / "templates/partials/_confirm_modal.html").read_text(encoding="utf-8")
        selection = (root / "templates/catalog/_selection.html").read_text(encoding="utf-8")
        script = selection.split("<script>")[1].split("</script>")[0]
        controls = """
            <input type="checkbox" id="catalog-select-page">
            <input type="checkbox" form="catalog-status" class="catalog-check" name="product_ids" value="81">
            <span id="catalog-summary"></span>
            <form id="catalog-status">
              <button name="operation" value="deactivate">Archive selected</button>
              <button name="operation" value="activate">Restore selected</button>
            </form>
            <form data-confirm="Remove &lt;item&gt;?"><button id="remove">Remove</button></form>
        """
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for width in (360, 1280):
                with self.traced_page(browser, "confirm", width, 720) as page:
                    page.set_content(controls + modal + "<script>" + script + "</script>")
                    page.add_style_tag(path=str(root / "static/css/confirm.css"))
                    for name in ("confirm", "app"):
                        page.add_script_tag(path=str(root / "static/js" / (name + ".js")))
                    page.evaluate("""() => {
                      window.sent = [];
                      document.addEventListener('submit', e => {
                        e.preventDefault();
                        sent.push(Object.fromEntries(new FormData(e.target, e.submitter)));
                      });
                    }""")
                    page.locator("#catalog-select-page").check()
                    archive = page.locator('[value="deactivate"]')
                    modal_box = page.locator("#confirmModal")
                    archive.click()
                    expect(modal_box).to_be_visible()
                    expect(page.get_by_role("button", name="Cancel")).to_be_focused()
                    page.keyboard.press("Escape")
                    expect(archive).to_be_focused()
                    archive.click()
                    page.mouse.click(2, 2)
                    expect(modal_box).not_to_be_visible()
                    page.locator("#remove").click()
                    expect(page.locator("#confirmMessage")).to_have_text("Remove <item>?")
                    page.get_by_role("button", name="Cancel").click()
                    self.assertEqual(page.evaluate("sent"), [])
                    for operation in ("activate", "deactivate"):
                        page.locator(f'[value="{operation}"]').click()
                        expect(modal_box).to_be_visible()
                        self.assertLessEqual(modal_box.bounding_box()["width"], width)
                        page.locator("#confirmOk").click()
                        expect(modal_box).not_to_be_visible()
                    self.assertEqual(page.evaluate("sent"), [
                        {"product_ids": "81", "operation": "activate"},
                        {"product_ids": "81", "operation": "deactivate"},
                    ])
            browser.close()


    def test_current_branch_stays_visible_while_filtering_and_reopening(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for width in (360, 1280):
                with self.traced_page(browser, "branch-picker", width, 720) as page:
                    page.set_content("""
                        <details class="workspace-pop workspace-switch">
                        <summary>Second</summary>
                        <div class="branch-current" aria-current="true">Operating now · Second</div>
                        <input type="search">
                        <form data-branch-switch>
                        <div id="branch-results" data-url="/branches" data-current="2"></div>
                        <p role="status"></p></form></details>
                    """)
                    page.evaluate("""() => {
                        window.fetch = async url => ({ok:true, json:async () => ({
                            results:[{id:1,branch:"Main",business:"Mart"},
                                     {id:2,branch:"Second",business:"Mart"}]
                                .filter(row => row.branch.includes(new URL(url,"https://example.test").searchParams.get("q")))
                        })});
                    }""")
                    page.add_script_tag(path=str(Path(settings.BASE_DIR) / "static/js/workspace.js"))
                    summary = page.locator("summary")
                    summary.click()
                    options = page.locator("#branch-results button")
                    expect(options).to_have_text(["MartMain"])
                    page.locator("input").fill("Missing")
                    expect(page.locator("[role=status]")).to_have_text("No matching branches.")
                    current = page.locator('[aria-current="true"]')
                    expect(current).to_be_visible()
                    summary.click()
                    summary.click()
                    expect(current).to_be_visible()
                    expect(page.locator("input")).to_have_value("")
                    expect(options).to_have_count(1)
            browser.close()


    def test_recipe_editor(self):
        from django.template.loader import render_to_string
        data = {"canCost": True, "options": [["Extras", "Shot"]],
                "ingredients": [{"id": 11, "label": "BEAN · Coffee beans", "unit": "g",
                                 "decimal": False, "cost": "0.50", "base": "11",
                                 "units": [{"key": "12:1000:1", "label": "mg", "ratio": 1000, "decimal": False}]}],
                "rows": [{"id": 11, "quantity": "18", "condition": 0}]}
        html = render_to_string("catalog/_recipe.html", {"recipe_editor": data, "product": {"pk": 1}})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            with self.traced_page(browser, "recipe", 390, 800) as page:
                page.set_content(html)
                page.add_script_tag(path=str(Path(settings.BASE_DIR) / "static/js/recipe.js"))
                expect(page.locator("#baseCost")).to_contain_text("9.00")
                amount = page.locator("#ingredientRows [name=amount]").first
                amount.fill("0.10")
                self.assertFalse(page.locator("#recipe").evaluate("el => el.checkValidity()"))
                page.locator("#ingredientRows [name=measure]").first.select_option("12:1000:1")
                amount.fill("100")
                expect(page.locator("[data-equivalent]").first).to_contain_text("0.1 g")
                expect(page.locator("#baseCost")).to_contain_text("0.05")
                page.locator("#ingredientRows [name=measure]").first.select_option("11")
                amount.fill("18")
                page.locator("#addIngredient").click()
                page.locator("#ingredientRows [list]").last.fill("BEAN · Coffee beans")
                page.locator("#ingredientRows [name=amount]").last.fill("9")
                page.locator("#ingredientRows select").last.select_option("1")
                expect(page.locator("#baseCost")).to_contain_text("9.00")
                expect(page.locator("[data-price]").last).to_have_text("4.5000")
                self.assertTrue(page.locator("#recipe").evaluate("el => el.checkValidity()"))
                page.locator("#ingredientRows button").last.click()
                page.locator("#ingredientRows button").last.click()
                self.assertFalse(page.locator("#recipe").evaluate("el => el.checkValidity()"))
                page.locator("#clearRecipe input").check()
                self.assertTrue(page.locator("#recipe").evaluate("el => el.checkValidity()"))
            browser.close()

    def test_kitchen_preparation_and_pickup(self):
        from django.template import Context, Template
        root = Path(settings.BASE_DIR)
        source = (root / "templates/sales/kitchen.html").read_text(encoding="utf-8")
        content = source.split("{% block content %}")[1].split("{% endblock %}")[0]
        html = Template(content).render(Context({"csrf_token": "test", "revision": "branch"}))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            with self.traced_page(browser, "kitchen", 390, 800) as page:
                page.set_content(html)
                page.add_style_tag(path=str(root / "static/css/kitchen.css"))
                page.evaluate("""() => {
                    let order = {id:1,version:1,number:'K001',status:'waiting',done:0,created:new Date(),
                        lines:[{id:1,quantity:'2',unit:'cup',name:'Latte',options:'Size: Large · Note: <ice>'},
                               {id:2,quantity:'1',unit:'pc',name:'Muffin'}]};
                    window.aesConfirm = async () => true;
                    window.fetch = async (url, options) => {
                        if (url.endsWith('/prepare/')) {
                            const line = order.lines.find(i => i.id === Number(options.body.get('line')));
                            line.prepared = options.body.get('done') === '1';
                            order.done = order.lines.filter(i=>i.prepared).length;
                            order.status = order.done===2 ? 'ready' : 'preparing';
                            order.version++;
                        }
                        if (url.endsWith('/claim/')) order = null;
                        return {ok:true, json:async()=>({ok:true,prepare:true,claim:true,orders:order?[structuredClone(order)]:[]})};
                    };
                }""")
                page.add_script_tag(path=str(root / "static/js/kitchen.js"))
                expect(page.locator("#dish1")).to_contain_text("Note: <ice>")
                page.locator("#dish1").click()
                expect(page.locator(".ticket-meta")).to_contain_text("1 of 2")
                expect(page.locator(".release")).to_have_count(0)
                page.locator("#dish2").click()
                expect(page.locator(".release")).to_be_visible()
                page.locator(".release").click()
                expect(page.locator("#tickets")).to_contain_text("No active orders")
            browser.close()

    def test_kiosk_categories_and_review(self):
        from django.template.loader import render_to_string
        root = Path(settings.BASE_DIR)
        menu = [dict(id=i, category=f"Group {i:03}", name=f"Item {i}", groups=[], price="25.00")
                for i in range(1, 201)]
        menu.append(dict(id=201, category="Group 199", name="Cake", groups=[], price="10.50"))
        html = render_to_string("sales/kiosk.html", {
            "menu": menu, "key": "demo", "csrf_token": "demo", "store": {"name": "Cafe", "currency_symbol": "₱"}})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for width in (390, 1365):
                with self.traced_page(browser, "many-categories", width, 768) as page:
                    url = self.live_server_url + reverse("sales:kiosk")
                    submissions = []
                    def screen(route):
                        if route.request.method == "POST":
                            submissions.append(route.request.post_data_json)
                            route.fulfill(json={"reference": "12345678"})
                        else:
                            route.fulfill(content_type="text/html", body=html)
                    page.route(url, screen)
                    for file in ("css/kiosk.css", "js/kiosk.js"):
                        page.route("**/" + file + "*", lambda r, req, file=file:
                                   r.fulfill(path=str(root / "static" / file)))
                    page.goto(url)
                    page.locator("#itemSearch").fill("Item 200")
                    page.locator("#tiles button").click()
                    if width == 390:
                        page.locator("#openCategories").click()
                    expect(page.locator("#categories button")).to_have_count(201)
                    page.locator("#categorySearch").fill("199")
                    expect(page.locator("#categories button:visible")).to_have_count(2)
                    page.locator("#categories button:visible").last.click()
                    expect(page.locator("#categoryName")).to_have_text("Group 199")
                    for button in page.locator("#tiles button").all():
                        button.click()
                    page.locator("#cartJump" if width == 390 else "#review").click()
                    expect(page.locator("#lines h3")).to_have_text(["Group 200", "Group 199"])
                    expect(page.locator(".subtotal")).to_contain_text(["25.00", "35.50"])
                    expect(page.locator("#total")).to_contain_text("60.50")
                    page.locator("[data-mode=away]").click()
                    self.assertFalse(submissions)
                    self.assertLessEqual(page.evaluate("document.body.scrollWidth"), width)
                    page.locator("#send").click()
                    expect(page.locator("#reference")).to_have_text("12345678")
                    self.assertEqual(len(submissions), 1)
                    self.assertEqual(submissions[0]["dining"], "away")
                    self.assertEqual([r["variant_id"] for r in submissions[0]["items"]], [200, 199, 201])
            browser.close()

    def test_kiosk_featured_menu(self):
        from apps.sales.kiosk import order_qr
        from django.template.loader import render_to_string
        root = Path(settings.BASE_DIR)
        menu = [{"name": "Iced latte", "price": "80", "category": "Coffee", "id": 1, "made_to_order": True,
                 "groups": [{"name": "Size", "mode": "one", "choices": [{"name": "Large", "price": "15"}]}],
                 "revision": "abc", "image": ""}]
        html = render_to_string("sales/kiosk.html", {
            "menu": menu, "key": "demo", "csrf_token": "demo", "store": {"name": "Cafe", "currency_symbol": "₱"}})
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            for width, height, mode in ((390, 800, "display"), (1024, 800, "manual"),
                                        (1080, 1920, "auto"), (820, 1180, "silent")):
                with self.traced_page(browser, "kiosk", width, height) as page:
                    page.emulate_media(color_scheme="dark" if mode in ("display", "manual") else "light")
                    url = self.live_server_url + reverse("sales:kiosk")
                    result = {"reference": "12345678", "qr": order_qr("12345678"), "dining": "here", "time": "2026-12-30 09:30",
                              "preferences": {"printing": mode, "paper": 58, "copies": 2, "reprint": True},
                              "slip": {"total": "190.00", "lines": [{"qty": 2, "name": "Iced latte",
                                        "details": "Large", "total": "190.00"}]}}
                    page.route(url, lambda r: r.fulfill(json=result) if r.request.method == "POST"
                               else r.fulfill(content_type="text/html", body=html))
                    supply = 2

                    def availability(route):
                        data = route.request.post_data_json
                        left = supply - sum(item["quantity"] for item in data["items"])
                        route.fulfill(json={"counts": [{"left": max(0, left), "short": left < 0}
                                                       for target in data["targets"]]})

                    page.route(url + "?availability=1", availability)
                    for file in ("css/kiosk.css", "js/kiosk.js"):
                        page.route("**/" + file + "*", lambda r, req, file=file:
                                   r.fulfill(path=str(root / "static" / file)))
                    page.clock.install()
                    page.goto(url)
                    page.evaluate("() => { window.calls = 0; window.print = () => {window.calls++;}; }")
                    if mode == "silent":
                        page.evaluate("() => { window.print = () => {window.calls++; throw Error('offline');}; }")
                    if height > width:
                        expect(page.locator("#cartJump")).to_be_visible()
                    expect(page.locator("#tiles .availability")).to_have_text("Up to 2 left")
                    page.locator("#tiles button").click()
                    expect(page.locator("#choices .primary")).to_be_disabled()
                    page.locator("#choices label").click()
                    expect(page.locator("#choices .availability")).to_have_text("2 left")
                    page.locator("#choices .primary").click()
                    expect(page.locator("#send")).to_be_disabled()
                    review = page.locator("#cartJump" if height > width else "#review")
                    review.click()
                    expect(page.locator("#cartTitle")).to_have_text("Review your order")
                    expect(page.locator("#lines h3")).to_have_text("Coffee")
                    expect(page.locator(".subtotal")).to_contain_text("95.00")
                    page.locator("[data-mode=here]").click()
                    page.locator("#edit").click()
                    page.locator("#tiles button").click()
                    page.locator("#choices label").click()
                    page.locator("#choices .primary").click()
                    expect(page.locator("#tiles .availability")).to_have_text("Sold out")
                    review.click()
                    expect(page.locator("#total")).to_contain_text("190.00")
                    self.assertLessEqual(page.evaluate("document.body.scrollWidth"), width)
                    expect(page.locator("#tiles .availability")).to_have_text("Sold out")
                    expect(page.locator("#lines .availability")).to_be_hidden()
                    expect(page.locator("#tiles button")).to_be_disabled()
                    expect(page.get_by_role("button", name="Add one Iced latte")).to_be_disabled()
                    supply = 1
                    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                    expect(page.locator("#lines .availability")).to_be_visible()
                    expect(page.locator("#lines .availability")).to_have_text("Reduce quantity")
                    expect(page.locator("#send")).to_be_disabled()
                    supply = 2
                    page.get_by_role("button", name="Remove one Iced latte").click()
                    expect(page.locator(".subtotal")).to_contain_text("95.00")
                    expect(page.locator("#lines .availability")).to_be_hidden()
                    page.get_by_role("button", name="Add one Iced latte").click()
                    expect(page.locator("#total")).to_contain_text("Grand total")
                    expect(page.locator("#send")).to_have_text("Proceed to payment")
                    with page.expect_request(lambda r: r.method == "POST" and r.url == url) as submitted:
                        page.locator("#send").click()
                    self.assertEqual(submitted.value.post_data_json["items"][0]["selection"]["picks"], [[0]])
                    expect(page.locator("#reference")).to_have_text("12345678")
                    expect(page.locator("#orderQr svg")).to_be_visible()
                    button = page.locator("#printSlip")
                    self.assertEqual(page.evaluate("window.calls"), int(mode in ("auto", "silent")))
                    if mode != "auto":
                        expect(page.locator("#resetCountdown")).to_contain_text("60 seconds")
                    else:
                        expect(page.locator("#resetCountdown")).to_contain_text("10 seconds")
                    if mode == "display":
                        expect(button).to_be_hidden()
                        continue
                    if mode == "silent":
                        expect(page.locator("#printStatus")).to_contain_text("Printer unavailable")
                        expect(page.locator("#reference")).to_be_visible()
                        continue
                    page.clock.fast_forward(7000 if mode == "auto" else 55000)
                    button.click()
                    expect(page.locator("#resetCountdown")).to_contain_text("10 seconds")
                    self.assertEqual(page.evaluate("window.calls"), 1 if mode == "manual" else 2)
                    expect(button).to_have_text("Reprint slip")
                    page.emulate_media(media="print")
                    expect(page.locator("#success")).to_be_hidden()
                    expect(page.locator("#paper section")).to_have_count(2)
                    expect(page.locator("#paper section svg")).to_have_count(2)
                    expect(page.locator("#paper section").first).to_contain_text("PAYMENT PENDING")
                    expect(page.locator("#paper section").first).to_contain_text("190.00")
                    expect(page.locator("#paper section").first).to_be_visible()
                    page.emulate_media(media="screen")
                    page.clock.fast_forward(8500)
                    expect(page.locator("#reference")).to_be_visible()
                    with page.expect_navigation():
                        page.clock.fast_forward(1600)
                    expect(page.locator("#shop")).to_be_visible()
                    expect(page.locator("#reference")).to_be_empty()
                    expect(page.locator("#orderQr svg, #paper section, #lines article")).to_have_count(0)
            browser.close()

    def test_weighing_station(self):
        from django.template import Context, Template
        from apps.catalog import ean
        source = (Path(settings.BASE_DIR) / "templates/sales/weighing.html").read_text(encoding="utf-8")
        html = Template("".join(source.split("{% block " + name + " %}")[1].split("{% endblock %}")[0]
                                for name in ("page_styles", "content", "extra_js")))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            with self.traced_page(browser, "weighing", 768, 1024) as page:
                page.set_content(html.render(Context(dict(mode="shelf", item=dict(selling_price=350), lots=[dict(pk=1)]))))
                for digit in "2.350":
                    page.locator(f'[data-digit="{digit}"]').click()
                page.locator('#weigh [name=tare]').fill("50")
                expect(page.locator("#net")).to_have_text("2.300 kg")
                expect(page.locator("#price")).to_have_text("805.00")
                page.locator('#weigh [name=count]').fill('10')
                expect(page.locator("#runTotal")).to_have_text("23.000 kg required")
                labels = [dict(name="Liempo", kg=2.3, amount=805, svg=ean.svg(code))
                          for code in ("2100125023002", "2100125015007")]
                page.set_content(html.render(Context(dict(ticket=labels[0], labels=labels))))
                page.emulate_media(media="print")
                expect(page.locator("#onlyLabel svg")).to_have_count(2)
                expect(page.locator("#onlyLabel svg").first).to_be_visible()
                expect(page.locator("#history")).to_be_hidden()
                expect(page.locator("#printPack")).to_be_hidden()
            browser.close()

    def test_touch_order_and_promotion_picker(self):
        from django.template import Context, Template
        root = Path(settings.BASE_DIR)
        source = (root / "templates/sales/pos.html").read_text(encoding="utf-8")

        def block(name):
            return source.split("{% block " + name + " %}")[1].split("{% endblock %}")[0]

        html = Template("<div class='main'><header>" + block("topbar_extra")
                        + "</header><main>" + block("content") + "</main></div>").render(Context({
            "restricted_workspace": True,
            "store": {"name": "Cafe", "currency_symbol": "₱"}, "warehouse": {"name": "Floor"},
            "config": {"initial": {"items": []}, "currency": "₱", "methods": [["cash", "Cash"]],
                       "canHold": True, "canViewHolds": True, "workspaceRevision": "test", "canCheckout": True,
                       "canCancelKiosk": True,
                       "urls": {"terminals": "terminals", "terminalAcquire": "acquire", "terminalHeartbeat": "heartbeat",
                                "terminalRelease": "release", "search": "menu", "lookup": "lookup", "preview": "preview"}},
        }))
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            with self.traced_page(browser, "touch-menu", 1320, 685) as page:
                pos = self.live_server_url + reverse("sales:pos")
                page.route(pos, lambda route: route.fulfill(content_type="text/html", body=html))
                page.goto(pos)
                page.add_style_tag(content="""
                    * {box-sizing:border-box} .d-none {display:none!important} .card {display:flex;flex-direction:column}
                    .row,.d-flex,.input-group {display:flex} .input-group input {min-width:0;flex:1}
                    .btn,input,select {min-height:30px} .card-body {min-width:0}
                """)
                for name in ("app.css", "pos-terminal.css"):
                    page.add_style_tag(path=str(root / "static/css" / name))
                page.evaluate("""() => {
                    window.fetch = async (url, options) => {
                        const terminal = {id:1, name:'Main', code:'01', owned_by_me:true};
                        let data = {ok:true, terminal, terminals:[terminal], token:'mock'};
                        if (String(url).includes('panel=holds')) data = {total:1,page:1,rows:[
                            {id:2,label:"Counter 2",date:"Today",lines:1,resume:"/resume"}]};
                        if (String(url).startsWith('menu?')) {
                            const page = Number(new URL(String(url), location.href).searchParams.get('page'));
                            window.menuParams = new URL(String(url), location.href).searchParams;
                            data = {categories:[[1,'Coffee',12],[2,'Bread',8],...Array.from({length:200},
                                (_,i)=>[i+3,'Category '+i,1])],page,more:page===1,results:page===2 ?
                                [{id:3,name:'Mocha',price:75,unit:'cup',made_to_order:true}] : [
                            {id:1,name:'Latte',price:70,unit:'cup',made_to_order:true,available:null,
                             has_recipe:true, menu_revision:'abc',menu_groups:[
                                {name:'Size',mode:'one',choices:[{name:'Regular',price:'0.00'},{name:'Large',price:'15.00'}]},
                                {name:'Extras',mode:'many',choices:[{name:'Shot',price:'5.00'}]}]},
                            {id:2,name:'Cookies',price:30,unit:'pc',available:0},
                            ...Array.from({length:40}, (_,i)=>({id:i+4,name:'Tea '+i,price:20,made_to_order:true}))]};
                        }
                        if (String(url).startsWith('lookup?')) data = {
                            id:77,name:'Onions',sku:'ON',price:100,unit:'kg',allow_decimal:true,
                            measure_mode:'weight',available:100,
                            ...(String(url).includes('2222222222222') ? {scale_quantity:'2.300',package:'2222222222222'} : {}),
                            ...(String(url).includes('2100125015007') ? {scale_quantity:'1.500',scale_value:'weight'} : {})
                        };
                        if (url === 'preview') {
                            const body = JSON.parse(options.body);
                            if (body.kiosk === 'queue') data = {orders:[
                                {reference:'87654321',device:'Door',terminal:'POS99',dining:'here',total:30,minutes:3},
                                {reference:'12345678',device:'Lobby',terminal:null,dining:'away',total:150,minutes:2}]};
                            if (body.kiosk === 'release') window.released = body.kiosk_claim;
                            if (body.kiosk === 'cancel') {
                                window.cancelled = body.reason;
                                data = {ok:true,cancelled:body.code};
                            }
                            if (body.kiosk === 'reduce') {
                                window.reduced = body.quantity;
                                data = {ok:true,claim:'reduced-token'};
                            }
                            if (body.kiosk === 'load') data = {ok:true,claim:'token',reference:'12345678',dining:'away',
                                items:[{id:3,name:'Mocha',price:75,unit:'cup',quantity:window.reduced || 2,featured:true,made_to_order:true}]};
                            if (body.servings) data.servings = body.servings.map(({selection}) => ({
                                left:selection?.picks[1]?.length ? 2 : selection?.picks[0]?.[0] === 1 ? 0 : 5,
                                limited_by:'Beans'
                            }));
                        }
                        return {ok:true, json:async () => data};
                    };
                }""")
                for name in ("app.js", "receipt-printer.js", "pos.js"):
                    page.add_script_tag(path=str(root / "static/js" / name))
                page.locator("#kioskOpen").click()
                expect(page.locator("#kioskCount")).to_have_text("2")
                expect(page.locator("#kioskQueue button").first).to_be_disabled()
                page.get_by_role("button", name="Load order 12345678").click()
                expect(page.locator("#dining")).to_have_value("away")
                expect(page.locator("#dining")).to_be_disabled()
                expect(page.locator("#cartBody")).to_contain_text("Mocha")
                expect(page.locator("#cartBody input")).to_be_disabled()
                page.evaluate("window.aesConfirm = async () => true")
                expect(page.locator("#holdBtn")).to_be_hidden()
                page.get_by_role("button", name="Remove one Mocha").click()
                expect(page.locator("#cartBody input")).to_have_value("1")
                page.locator("#parkKiosk").click()
                expect(page.locator("#diningBox")).to_be_hidden()
                page.wait_for_function("window.released === 'reduced-token'")
                page.locator("#kioskOpen").click()
                page.locator("#kioskCode").fill("12345678")
                page.locator("#kioskCode").press("Enter")
                expect(page.locator("#cartBody")).to_contain_text("Mocha")
                expect(page.locator("#cartBody input")).to_have_value("1")
                page.locator("#cancelKiosk").click()
                page.locator("#keepKiosk").click()
                expect(page.locator("#cartBody")).to_contain_text("Mocha")
                page.locator("#cancelKiosk").click()
                page.locator("#cancelKioskReason").fill("Duplicate")
                page.get_by_role("button", name="Confirm cancellation").click()
                expect(page.locator("#diningBox")).to_be_hidden()
                self.assertEqual(page.evaluate("window.cancelled"), "Duplicate")
                expect(page.locator("#cancelKiosk")).to_be_hidden()
                scan = page.locator("#scan")
                scan.fill("ON")
                scan.press("Enter")
                page.locator("#measureUnit").select_option("1000")
                for digit in "325":
                    page.locator(f'#measureDialog [data-key="{digit}"]').click()
                page.locator("#measureSave").click()
                edit = page.get_by_role("button", name="Edit quantity for Onions")
                expect(edit).to_have_text("0.325 kg")
                scan.fill("2100125015007")
                scan.press("Enter")
                expect(edit).to_have_text("1.825 kg")
                edit.click()
                page.locator("#measureAmount").fill("0.0001")
                expect(page.locator("#measureSave")).to_be_disabled()
                page.locator("#measureAmount").fill("1.2")
                page.locator("#measureSave").click()
                expect(edit).to_have_text("1.200 kg")
                for _ in range(2):
                    scan.fill("2222222222222")
                    scan.press("Enter")
                    expect(scan).to_have_value("")
                expect(page.locator("#cartBody tr")).to_have_count(2)
                expect(page.get_by_role("button", name="Sealed package 2222222222222")).to_be_disabled()
                page.locator("#cartBody .text-danger").last.click()
                page.locator("#cartBody .text-danger").click()
                expect(page.locator("#cartEmpty")).to_be_visible()
                toggle = page.locator("#saleToggle")
                expect(toggle).to_be_hidden()
                page.locator("#menuToggle").click()
                expect(page.locator("#menuTiles button").nth(1)).to_be_disabled()
                expect(page.locator("#posCheckoutPanel")).to_be_hidden()
                page.locator("#menuCategory").click()
                expect(page.locator("#categoryCards button")).to_have_count(202)
                for term in ("bread", "coffee"):
                    page.locator("#categorySearch").fill(term)
                    page.locator("#categoryCards button").click()
                expect(page.locator("#categoryCount")).to_have_text("2 selected")
                page.locator("#categoryApply").click()
                expect(page.locator("#menuCategory")).to_contain_text("2 categories")
                page.locator("#featuredSearch").fill("tea")
                page.wait_for_function("window.menuParams.get('q') === 'tea'")
                page.locator("#menuCategory").click()
                page.locator("#categoryClear").click()
                page.keyboard.press("Escape")
                expect(page.locator("#menuCategory")).to_contain_text("2 categories")
                page.locator("#menuTiles").evaluate("el => el.scrollTop = el.scrollHeight")
                expect(page.locator("#menuTiles button").last).to_contain_text("Mocha")
                expect(page.locator("#menuTiles button")).to_have_count(43)
                self.assertEqual(page.evaluate("window.menuParams.get('category')"), "2,1")
                self.assertEqual(page.evaluate("window.menuParams.get('q')"), "tea")
                page.locator("#menuReset").click()
                expect(page.locator("#menuCategory")).to_contain_text("All featured")
                page.locator("#posHeld").click()
                expect(page.locator("#heldRows")).to_contain_text("Counter 2")
                page.keyboard.press("Escape")
                latte = page.locator("#menuTiles button").first
                latte.scroll_into_view_if_needed()
                expect(latte).to_contain_text("Up to 5 servings left")
                latte.click()
                add = page.locator("#orderForm button[type=submit]")
                add.click()
                expect(page.locator("#orderOptions")).to_be_visible()
                page.locator("#orderGroups label").nth(1).click()
                expect(page.locator("#orderAvailability")).to_contain_text("Sold out")
                expect(add).to_be_disabled()
                page.locator("#orderGroups label").last.click()
                expect(page.locator("#orderAvailability")).to_contain_text("2 servings left · Limited by Beans")
                page.locator("#orderNote").fill("Less ice")
                expect(page.locator("#orderGroups")).to_contain_text("+₱15.00")
                expect(page.locator("#orderPrice")).to_have_text("₱90.00")
                add.click()
                expect(page.locator("#cartBody")).to_contain_text("Shot · Note: Less ice")
                page.set_viewport_size({"width": 390, "height": 800})
                toggle.click()
                expect(page.locator("#saleItems")).to_be_hidden()
                for _ in range(2):
                    latte.click()
                    page.locator("#orderGroups label").first.click()
                    expect(add).to_be_in_viewport()
                    add.click()
                expect(page.locator("#cartItemCount")).to_have_text("3 items")
                expect(page.locator("#saleItems")).to_be_hidden()
                toggle.click()
                expect(page.locator("#cartBody tr")).to_have_count(2)
                expect(page.locator("#cartBody tr").last.locator("input")).to_have_value("2")
                expect(page.locator("#cartBody tr").last).to_contain_text("5 more available")
                expect(page.locator("#cartBody tr").last.get_by_role("button", name="Item details · Latte · Made to order")).to_be_visible()
                expect(page.locator("#cartBody")).to_contain_text("Latte")
                for width in (1320, 820, 390):
                    page.set_viewport_size({"width": width, "height": 800})
                    expect(page.locator("#mobileCartToggle")).to_be_in_viewport()
                    expect(page.locator("#posCheckoutPanel")).to_be_hidden()
                    page.locator("#menuCategory").click()
                    page.locator("#categorySearch").fill("Category 199")
                    page.locator("#categoryCards button").click()
                    expect(page.locator("#categoryApply")).to_be_in_viewport()
                    page.locator("#categoryCards button").click()
                    expect(page.locator("#categoryCount")).to_have_text("All featured")
                    page.locator("#categoryCancel").click()
                    height = page.locator("#menuTiles").evaluate("el => el.clientHeight")
                    toggle.click()
                    expect(toggle).to_have_attribute("aria-expanded", "false")
                    expect(page.locator("#saleItems")).to_be_hidden()
                    expect(toggle).to_be_in_viewport()
                    self.assertGreater(page.locator("#menuTiles").evaluate("el => el.clientHeight"), height)
                    page.locator("#mobileCartToggle").click()
                    expect(page.locator("#chargeBtn")).to_be_visible()
                    # Wide screens preserve the minimized panel for ordinary sales.
                    if width < 768:
                        expect(page.locator("#saleItems")).to_be_visible()
                    else:
                        expect(page.locator("#saleItems")).to_be_hidden()
                    difference = page.locator(".pos-action-grid").evaluate(
                        "el => el.clientWidth - el.querySelector('#chargeBtn').offsetWidth")
                    self.assertAlmostEqual(difference, 0, delta=2)
                    page.locator("#mobileCartToggle").click()
                    expect(page.locator("#saleItems")).to_be_hidden()
                    toggle.click()
                    expect(page.locator("#saleItems")).to_be_visible()
                    expect(page.locator("#cartBody tr").last.locator("input")).to_have_value("2")
                    expect(page.locator("#cartBody")).to_contain_text("Latte")
                toggle.click()
                page.locator("#menuToggle").click()
                expect(toggle).to_be_hidden()
                expect(page.locator("#saleItems")).to_be_visible()
                page.locator("#menuToggle").click()
                expect(page.locator("#saleItems")).to_be_hidden()
                page.set_content("""
                    <div><select id="id_products" multiple><option value="1">Coffee</option></select></div>
                    <select id="id_discount_type"><option>percent</option><option>amount</option></select>
                    <input id="id_discount_value" value="10"><span id="promoCount"></span>
                    <table id="promoPreview"><tbody id="promoRows"></tbody></table>
                    <script type="application/json" id="promotion-prices">{"1":[["BEAN","24.00"]]}</script>
                """)
                page.add_script_tag(path=str(root / "static/js/promotion-picker.js"))
                page.locator("#promoSearch").fill("bean")
                page.locator("#promoSearch").press("Enter")
                expect(page.locator("#promoRows")).to_contain_text("21.60")
                page.locator("#id_discount_type").select_option("amount")
                expect(page.locator("#promoRows")).to_contain_text("14.00")
                page.locator("#promoRows button").click()
                expect(page.locator("#promoCount")).to_have_text("0")
            browser.close()

    def test_pos_compact_discounted_rows_and_details(self):
        from django.template import Context, Template
        root = Path(settings.BASE_DIR)
        source = (root / "templates/sales/pos.html").read_text(encoding="utf-8")
        def block(name):
            return source.split("{% block " + name + " %}")[1].split("{% endblock %}")[0]
        markup = ("<div class='main'><header class='topbar'>" + block("topbar_extra")
                  + "</header><main>" + block("content") + "</main></div>")
        items = [dict(id=i, name="Brown rice", sku="SM-006", quantity=1, unit="smkg",
                      price=70, available=24) for i in range(1, 16)]
        html = Template(markup).render(Context({
            "store": {"name": "Main store", "currency_symbol": "₱"}, "warehouse": {"name": "Floor"},
            "config": {"initial": {"items": items}, "currency": "₱", "methods": [["cash", "Cash"]],
                       "canDiscount": True, "includeTax": True, "canCheckout": True,
                       "urls": {"terminals": "terminals", "terminalAcquire": "acquire", "terminalHeartbeat": "heartbeat", "terminalRelease": "release",
                                "shift": "shift", "preview": "preview",
                                "checkout": "charge", "lookup": "lookup"}},
        }))
        from django.template.loader import render_to_string
        receipt = render_to_string("sales/receipt.html", {
            "sale": {"number": "TEST-001", "status": "completed"}, "total_quantity": 15,
        })
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            with self.traced_page(browser, "pos-compact", 1320, 685) as page:
                pos = self.live_server_url + reverse("sales:pos")
                page.route(pos, lambda route: route.fulfill(content_type="text/html", body=html))
                page.goto(pos)
                page.evaluate("html => window.paperHTML = html", receipt)
                # Basic framework utilities keep this isolated fixture independent of the CDN.
                page.add_style_tag(content="""
                    * {box-sizing:border-box} body {margin:0;font:16px/1.5 Arial}
                    .d-none {display:none!important} .card {display:flex;flex-direction:column}
                    .d-flex,.input-group,.row {display:flex} .row {flex-wrap:wrap}
                    .input-group input {min-width:0;flex:1} .form-control {width:100%}
                    .topbar {height:54px} table {width:100%;border-collapse:collapse}
                    .d-grid {display:grid} .col-5 {width:42%} .col-7 {width:58%}
                    .btn,input,select {min-height:30px} .card-body {min-width:0}
                """)
                for name in ("app.css", "pos-terminal.css"):
                    page.add_style_tag(path=str(root / "static/css" / name))
                page.evaluate("""() => {
                    document.body.classList.add('sidebar-collapsed');
                    window.sales = [];
                    window.acquires = window.prints = 0;
                    document.getElementById('receiptPaper').contentWindow.print = () => window.prints++;
                    window.fetch = async (url, options) => {
                        if (url === 'shift') {
                            const summary = {'Opening cash':'2000.00', 'Cash sales':'0', 'Cash in':'200.25',
                                'Cash out':'100.00', 'Expected cash':'2100.25'};
                            const op = JSON.parse(options.body).action;
                            const report = op === 'shift_read' ? summary : null;
                            if (op === 'cash_refund') window.payout = JSON.parse(options.body);
                            if (op === 'pickup_options') return {ok:true, json:async () => ({
                                collectors:[{id:'8', name:'Collector'}]})};
                            if (op === 'pickup_request') {
                                const fields = JSON.parse(options.body);
                                if (fields.amount === '9999') return {ok:false,json:async () => ({error:'Amount too high'})};
                                window.pickup = {id:11, amount:fields.amount, collector:'Collector', waiting:true};
                            }
                            if (op === 'pickup_cancel') window.pickup = null;
                            if (op === 'pickup_accept') window.pickup.paused = true;
                            if (op === 'pickup_release') window.pickup = null;
                            if (op === 'begin_close') window.counting = true;
                            if (op === 'cancel_close') window.counting = false;
                            if (op === 'review_close') return {ok:true,json:async () => ({preview:summary,recipient:'Test',personal:true})};
                            if (op === 'shift_close') return {ok:true,json:async () => ({
                                closed:{id:2,personal:true,recipient:'Test',terminal:'01',branch:'Main',cashier:'Test',time:'12:00'},report:summary
                            })};
                            return {ok:true, json:async () => ({enabled:true, mine:!window.recovery, owner:!!window.recovery, shift:2, cashier:'Test',
                                closing:!!window.counting, recipients:[{id:'7',name:'Test',personal:true},{id:'8',name:'Collector'}], rights:['shift_read','shift_close','cash_in','cash_out','cash_refund','handover_cash'], report, pickup:window.pickup, history_url:"/sales/cash-drawers/history/",
                                refunds:window.payout ? [] : [{id:21,number:'RET-21',sale:'POS-13',amount:'12.50'}], history:[{id:1, cashier:'Test', closed:'12:00',
                                    summary:{...summary, 'Counted cash':'2050.25', Variance:'-50.00'}}]})};
                        }
                        if (url === 'acquire') window.acquires++;
                        if (url === 'charge') {
                            window.sales.push(JSON.parse(options.body));
                            return {ok:true, json:async () => ({ok:true, number:'TEST-001',
                                printer:window.sales.length >= 2 ? {auto_print:window.sales.length > 2, receipt_preview:true,
                                    profile_id:7, drawer_pin:2, printer_label:'Counter', receipt_format:window.sales.length > 2 ? 'roll57' : 'a4_58',
                                    receipt_copies:2, simulate_drawer:false} : {}, print_job:'a'.repeat(32), drawer_ticket:{signature:'test'},
                                receipt_url:'/test-paper?print=1', total:'997.50', cash_received:'1000', change:'2.50'})};
                        }
                        if (url === location.origin + '/test-paper') {
                            if (window.failPaper) return {ok:false};
                            return {ok:true, text:async () => window.paperHTML};
                        }
                        if (url.startsWith('lookup?')) return {ok:true, json:async () => ({
                            id:1, name:'Brown rice', price:70, available:24, unit:'smkg'
                        })};
                        const terminal = {id:1, name:'Main', code:'01', owned_by_me:true};
                        const data = {ok:true, terminal, terminals:[terminal], token:'mock'};
                        if (url === 'preview') {
                            data.items = JSON.parse(options.body).items.map(item => ({
                                variant_id:item.variant_id, unit_price:70, gross:70, discount:3.5,
                                discount_type:'promotion', promotion_name:'Rice special', line_total:66.50
                            }));
                            data.totals = {subtotal:1050, discount_total:52.5, tax_total:0,total:997.5};
                        }
                        return {ok:true, json: async () => data};
                    };
                }""")
                page.add_script_tag(path=str(root / "static/js/app.js"))
                page.add_script_tag(path=str(root / "static/js/receipt-printer.js"))
                page.add_script_tag(path=str(root / "static/js/print-agent.js"))
                page.add_script_tag(path=str(root / "static/js/pos.js"))
                page.locator("#shiftButton").click()
                panel = page.locator("#shiftContent")
                page.locator('#shiftMenu [data-action="cash_refund"]').click()
                panel.locator('[data-refund="21"]').click()
                expect(panel).to_contain_text("RET-21")
                expect(panel).to_contain_text("POS-13")
                expect(panel).to_contain_text("₱12.50")
                page.locator("#payRefund").click()
                toast = page.locator("#shiftToast")
                dialog = page.locator("#shiftPanel")
                expect(toast).to_contain_text("Payout recorded for RET-21")
                expect(dialog).not_to_be_visible()
                self.assertEqual(page.evaluate("window.payout.refund"), 21)
                for action, label in [("cash_in", "Cash in"), ("cash_out", "Cash out")]:
                    page.locator("#shiftButton").click()
                    page.locator(f'#shiftMenu [data-action="{action}"]').click()
                    if action == "cash_out":
                        expect(panel).to_contain_text("Use Cash refunds for pending payouts")
                    page.locator("#shiftAmount").fill("45")
                    page.locator("#shiftNote").fill("Float adjustment")
                    page.locator("#shiftForm [type=submit]").click()
                    expect(dialog).not_to_be_visible()
                    expect(toast).to_contain_text(label + " recorded · ₱45.00")
                page.locator("#shiftButton").click()
                page.locator('#shiftMenu [data-action="pickup_options"]').click()
                page.locator("#pickupAmount").fill("9999")
                page.locator("#pickupRequest button").click()
                expect(page.locator("#shiftError")).to_have_text("Amount too high")
                page.locator("#pickupAmount").fill("100")
                page.locator("#pickupRequest button").click()
                expect(toast).to_contain_text("Pickup requested · Collector · ₱100.00")
                expect(dialog).not_to_be_visible()
                page.locator("#pickupNotice").click()
                expect(panel.locator('[data-op="pickup_accept"]')).to_have_count(0)
                panel.locator('[data-op="pickup_cancel"]').click()
                expect(dialog).not_to_be_visible()
                expect(toast).to_contain_text("Collection cancelled")
                page.locator("#shiftButton").click()
                page.locator('#shiftMenu [data-action="shift_read"]').click()
                expect(panel).to_contain_text("Shift remains open")
                expect(page.locator("#shiftReading")).to_contain_text("Shift X-reading #2")
                expect(panel.locator('[data-op="print_x"]')).to_be_enabled()
                expect(panel.locator(":scope > div.mb-3").filter(has_text="Expected cash")).to_contain_text("₱2,100.25")
                expect(panel.locator("summary")).to_have_count(0)
                page.locator("#shiftDismiss").click()
                page.locator("#shiftButton").click()
                page.locator('#shiftMenu [data-action="history"]').click()
                history_link = panel.locator("#fullShiftHistory")
                expect(history_link).to_have_attribute("target", "_blank")
                expect(history_link).to_have_attribute("href", "/sales/cash-drawers/history/?terminal=1")
                panel.locator("summary").click()
                history = panel.locator("details")
                for value in ("₱2,000.00", "₱0.00", "₱200.25", "₱100.00", "₱2,100.25", "₱2,050.25", "₱-50.00"):
                    expect(history).to_contain_text(value)
                expect(panel).not_to_contain_text("NaN")
                expect(panel.locator("button[data-op]")).to_have_count(0)
                page.locator("#shiftDismiss").click()
                page.locator("#closeShift").click()
                expect(page.locator("#shiftError")).to_contain_text("Complete or clear this cart")
                page.locator("#shiftDismiss").click()
                expect(page.locator("#cartBody .pos-saving")).to_have_count(15)
                expect(page.locator("#posSaleTools #posHeld")).to_be_visible()
                expect(page.locator("#cartItemCount")).to_have_text("15 items")
                row = page.locator("#cartBody tr").first
                self.assertLessEqual(row.bounding_box()["height"], 50)
                expect(row.locator(".pos-item-name")).to_be_visible()
                self.assertTrue(page.locator(".pos-cart").evaluate("el => el.scrollWidth <= el.clientWidth + 1"))
                expect(page.locator("#posCheckoutPanel")).to_be_hidden()
                page.locator("#mobileCartToggle").click()
                expect(page.locator("#chargeBtn")).to_be_in_viewport()
                page.keyboard.press("Escape")
                expect(page.locator("#posCheckoutPanel")).to_be_hidden()
                row.locator(".pos-line-info").click()
                expect(page.locator("#posLineFacts")).to_contain_text("Rice special")
                expect(page.locator("#posLineFacts")).to_contain_text("SM-006")
                page.keyboard.press("Escape")
                expect(page.locator("#posLineInfo")).not_to_be_visible()
                close = page.get_by_role("button", name="Close item details")
                for _ in range(3):
                    row.locator(".pos-line-info").click()
                    expect(close).to_be_enabled()
                    expect(close).to_have_text("")
                    close.click()
                    expect(page.locator("#posLineInfo")).not_to_be_visible()
                expect(page.locator("#cartItemCount")).to_have_text("15 items")
                page.locator("#posExpand").click()
                expect(page.locator("#posExpand")).to_have_attribute("aria-pressed", "true")
                page.locator("#posExpand").click()
                expect(page.locator("#posExpand")).to_have_attribute("aria-pressed", "false")
                page.set_viewport_size({"width": 390, "height": 800})
                page.locator("#mobileCartToggle").click()
                expect(row).to_be_visible()
                self.assertTrue(page.locator(".pos-cart").evaluate("el => el.scrollWidth <= el.clientWidth + 1"))
                page.set_viewport_size({"width": 1320, "height": 685})
                page.locator(".pay-amount").fill("1000")
                page.locator("#mobileCartToggle").click()
                expect(page.locator("#posCheckoutPanel")).to_be_hidden()
                page.locator("#mobileCartToggle").click()
                expect(page.locator(".pay-amount")).to_have_value("1000")
                page.locator("#chargeBtn").click()
                expect(page.locator("#saleComplete")).to_be_visible()
                expect(page.locator("#paidChange")).to_have_text("₱2.50")
                expect(page.locator("#cashReceived")).to_have_text("₱1,000.00")
                expect(page.locator("#saleHeading")).to_have_text("Cash drawer open")
                expect(page.locator("#drawerArt")).to_be_visible()
                page.keyboard.press("Enter")
                page.keyboard.press("Escape")
                page.mouse.click(8, 8)
                expect(page.locator("#saleComplete")).to_be_visible()
                page.locator("#scan").evaluate("el => el.focus()")
                expect(page.locator("#scan")).not_to_be_focused()
                expect(page.frame_locator("#receiptPaper").locator(".receipt")).to_contain_text("TEST-001")
                expect(page.locator("#printReceipt")).to_have_text("Print again")
                page.locator("#printReceipt").click()
                self.assertEqual(page.evaluate("window.prints"), 2)
                page.locator("#nextSale").click()
                expect(page.locator("#scan")).to_be_focused()
                expect(page.locator("#cartItemCount")).to_have_text("0 items")
                expect(page.locator("#posCheckoutPanel")).to_be_hidden()
                expect(page.locator("#chargeBtn")).to_be_disabled()
                expect(page.locator(".pay-amount")).to_have_value("")
                page.evaluate("window.failPaper = true")
                page.locator("#scan").fill("SM-006")
                page.locator("#scan").press("Enter")
                expect(page.locator("#cartBody .pos-saving")).to_have_count(1)
                page.locator("#mobileCartToggle").click()
                page.locator(".pay-amount").fill("1000")
                page.locator("#chargeBtn").click()
                expect(page.locator("#printReceipt")).to_have_text("Retry receipt")
                expect(page.locator("#saleHeading")).to_have_text("Payment complete")
                self.assertEqual(page.evaluate("window.prints"), 2)
                page.evaluate("window.failPaper = false")
                page.locator("#printReceipt").click()
                expect(page.locator("#printReceipt")).to_have_text("Print again")
                expect(page.frame_locator("#receiptPaper").locator(".receipt")).to_have_count(2)
                expect(page.locator("#receiptPaper")).to_have_class("show-preview")
                page.keyboard.press("Escape")
                expect(page.locator("#saleComplete")).to_be_visible()
                page.set_viewport_size({"width": 390, "height": 800})
                expect(page.locator("#nextSale")).to_be_in_viewport()
                page.locator("#nextSale").click()
                expect(page.locator("#saleComplete")).not_to_be_visible()
                expect(page).to_have_url(pos)
                self.assertEqual(page.evaluate("window.acquires"), 1)
                self.assertEqual(page.evaluate("window.prints"), 3)
                sales = page.evaluate("window.sales")
                self.assertEqual(len(sales), 2)
                self.assertNotEqual(sales[0]["key"], sales[1]["key"])
                page.set_viewport_size({"width": 1320, "height": 685})
                page.locator("#scan").fill("SM-006")
                page.locator("#scan").press("Enter")
                expect(page.locator("#cartBody .pos-saving")).to_have_count(1)
                page.locator("#mobileCartToggle").click()
                page.locator(".pay-amount").fill("1000")
                page.locator("#autoPrint").click()
                expect(page.locator("#autoPrint")).to_have_accessible_name("Auto-print on")
                page.locator("#autoPrint").click()
                expect(page.locator("#autoPrint")).to_have_accessible_name("Auto-print off")
                expect(page.locator("#chargeBtn")).to_have_text("Charge")
                page.locator("#chargeBtn").click()
                expect(page.locator("#printReceipt")).to_be_enabled()
                expect(page.locator("#printReceipt")).to_have_text("Print receipt")
                self.assertEqual(page.evaluate("window.prints"), 3)
                page.locator("#printReceipt").click()
                self.assertEqual(page.evaluate("window.prints"), 4)
                page.locator("#nextSale").click()
                page.evaluate("""() => {
                    const frame = document.createElement('iframe');
                    frame.id = 'testReceiptFrame';
                    document.body.append(frame);
                    frame.contentWindow.print = () => window.prints++;
                }""")
                page.locator("#posPrinterTest").click()
                expect(page.frame_locator("#testReceiptFrame").locator(".receipt")).to_have_count(2)
                expect(page.frame_locator("#testReceiptFrame").locator(".receipt").first).to_contain_text("TEST ONLY")
                self.assertEqual(page.evaluate("window.prints"), 5)
                self.assertEqual(page.evaluate("window.sales.length"), 3)
                page.evaluate("""() => {
                    const original = window.fetch;
                    window.jobs = []; window.pulses = [];
                    window.fetch = async (url, opts) => {
                        if (!url.startsWith('http://127.0.0.1:17853/')) return original(url, opts);
                        if (opts.headers.Authorization !== 'Bearer test-code') throw Error('Wrong code');
                        if (url.endsWith('/drawer')) window.pulses.push(JSON.parse(opts.body));
                        if (url.endsWith('/receipt')) {
                            window.jobs.push(JSON.parse(opts.body));
                            if (window.jobs.length === 2) throw Error('Offline');
                        }
                        return {ok:true,json:async () => ({status:url.endsWith('/status')?'ready':'queued',queue:'Test USB',drawer_session:'test-session',drawer_pin:2})};
                    };
                }""")
                page.locator("#agentOpen").click()
                page.locator("#agentCode").fill("test-code")
                page.locator("#agentCheck").click()
                expect(page.locator("#agentStatus")).to_contain_text("Test USB")
                page.locator("#agentEnable").click()
                page.locator("#agentPanel button.btn-close").click()
                page.locator("#autoPrint").click()
                for result in ("Submitted to Test USB", "Offline"):
                    page.locator("#scan").fill("SM-006")
                    page.locator("#scan").press("Enter")
                    expect(page.locator("#cartBody .pos-saving")).to_have_count(1)
                    page.locator("#mobileCartToggle").click()
                    page.locator(".pay-amount").fill("1000")
                    page.locator("#chargeBtn").click()
                    expect(page.locator("#receiptStatus")).to_contain_text(result)
                    self.assertEqual(page.evaluate("window.prints"), 5)
                    if result == "Offline":
                        page.locator("#printReceipt").click()
                        expect(page.frame_locator("#receiptPaper").locator(".copy-label").first).to_have_text("REPRINT")
                        self.assertEqual(page.evaluate("window.prints"), 6)
                    page.locator("#nextSale").click()
                self.assertEqual(page.evaluate("window.pulses.length"), 2)
                self.assertEqual(page.evaluate("window.sales[3].drawer_session"), "test-session")
                jobs = page.evaluate("window.jobs")
                self.assertEqual(len(jobs), 2)
                self.assertEqual((jobs[0]["profile"], jobs[0]["copies"], jobs[0]["width"]), (7, 2, 57))
                self.assertIn("TEST-001", jobs[0]["text"])
                self.assertEqual(page.evaluate("window.sales.length"), 5)
                page.evaluate("window.pickup = {id:12, amount:'40', collector:'Owner', paused:false}")
                page.locator("#shiftButton").click()
                page.locator('#shiftMenu [data-action="history"]').click()
                page.locator("#shiftDismiss").click()
                page.locator("#pickupNotice").click()
                panel.locator('[data-op="pickup_accept"]').click()
                expect(page.locator("#stageTitle")).to_have_text("Collection in progress")
                expect(page.locator("#posWorkspace")).not_to_be_visible()
                panel.locator('[data-op="pickup_release"]').click()
                expect(page.locator("#posWorkspace")).to_be_visible()
                expect(page.locator("#pickupNotice")).not_to_be_visible()
                page.locator("#closeShift").click()
                panel.locator('[data-op="continue"]').click()
                expect(page.locator("#posWorkspace")).to_be_visible()
                page.locator("#closeShift").click()
                panel.locator('[data-op="begin_close"]').click()
                expect(page.locator("#posWorkspace")).not_to_be_visible()
                page.locator("#stageExit").click()
                expect(page.locator("#posWorkspace")).to_be_visible()
                page.locator("#closeShift").click()
                panel.locator('[data-op="begin_close"]').click()
                page.locator("#shiftAmount").fill("2100.25")
                page.locator("#drawerMode").select_option("retain")
                page.locator("#drawerPortion").fill("1000")
                expect(page.locator("#drawerTotals")).to_contain_text("Collect ₱1,100.25 · Leave ₱1,000.00")
                expect(page.locator("#drawerRecipient")).to_be_visible()
                expect(page.locator("#drawerAck")).not_to_be_checked()
                page.locator("#drawerRecipient").select_option(label="Test (myself · owner)")
                page.locator("#drawerAck").check()
                page.locator("#shiftForm [type=submit]").click()
                expect(panel).to_contain_text("taking personal custody")
                panel.locator('[data-op="finalize"]').click()
                expect(page.locator("#stageTitle")).to_have_text("Shift closed")
                expect(panel).to_contain_text("Personal custody confirmed at close")
                expect(panel).not_to_contain_text("Awaiting receipt")
                expect(page.locator("#posWorkspace")).not_to_be_visible()
                panel.locator('[data-op="return"]').click()
                expect(page.locator("#terminalCards button")).to_be_visible()
                expect(page.locator("#posWorkspace")).not_to_be_visible()
                page.evaluate("window.counting = false; window.recovery = true")
                page.locator("#terminalCards button").click()
                expect(page.locator("#stageTitle")).to_have_text("Shift recovery")
                panel.locator('[data-op="shift_close"]').click()
                expect(dialog).not_to_be_visible()
                expect(panel).to_contain_text("Close shift #2?")
                panel.locator('[data-op="continue"]').click()
                panel.locator('[data-op="shift_close"]').click()
                panel.locator('[data-op="begin_close"]').click()
                expect(page.locator("#shiftAmount")).to_be_visible()
                page.locator("#stageExit").click()
                expect(page.locator("#stageExit")).to_have_text("Release terminal to cashier")
                page.locator("#stageExit").click()
                expect(page.locator("#terminalCards button")).to_be_visible()
                page.evaluate("""() => {
                    window.fetch = async () => ({ok:true, json:async () => ({terminals:[
                        {id:1, code:'POS1', name:'Main', owner_recovery:true, in_use:true, invoice:''}
                    ]})});
                    document.dispatchEvent(new Event('visibilitychange'));
                }""")
                expect(page.locator("#terminalMessage")).to_contain_text("Your shift is still open on POS1")
                page.evaluate("""() => {
                    window.fetch = async () => ({ok:true, json:async () => ({terminals:[
                        {id:1, name:'Main', state:'In use', occupied_by:'Clerk', in_use:true, invoice:''},
                        {id:2, name:'Side', state:'Invoice unavailable', in_use:true, invoice:'No active series'},
                        {id:3, name:'Front', state:'Accept handover', in_use:false, invoice:''}
                    ]})});
                    document.dispatchEvent(new Event('visibilitychange'));
                }""")
                cards = page.locator("#terminalCards")
                expect(cards).to_contain_text("In use · Clerk")
                expect(cards.locator("button.btn-outline-danger")).to_be_disabled()
                expect(cards.locator("button.btn-outline-success")).to_contain_text("Accept handover")
                expect(cards.locator("button.btn-outline-success")).to_be_enabled()
            browser.close()

    def test_customer_product_picker_desktop_and_mobile(self):
        import json
        from decimal import Decimal
        from types import SimpleNamespace
        from django.template.loader import render_to_string
        from apps.catalog.tests.video_fixtures import VIDEO_MP4

        def option(pk, size, color, price):
            return {"id": pk, "variant_name": f"{size} {color}", "size": size, "color": color,
                    "unit": "pc", "quantity_step": "1", "applied_price": Decimal(price),
                    "retail": Decimal(price), "trade": None, "price_label": "Retail price", "image_url": "", "available": "100"}
        options = [option(11, "34", "Black", "50"), option(12, "36", "White", "75")]
        fragment = render_to_string("customer_portal/_product_quick_view.html", {
            "storefront": SimpleNamespace(pk=1), "product_name": "Demo shoes", "product_category": "Shoes",
            "currency": "₱", "variants": options, "initial_option": options[0], "can_order": True,
            "video_url": "/customer-portal/business/1/product/1/?video=1",
            "availability_url": "/picker-availability/",
        })
        fixture = """<div class="catalog-shell"><div id="catalog-groups"><article data-product="1">
          <a data-product-open href="/customer-portal/business/1/product/1/">Demo shoes</a></article></div>
          <span id="catalog-cart-count">0</span><dialog id="product-dialog" class="product-dialog">
          <button type="button" class="product-dialog-close">Close</button>
          <div id="product-dialog-content"></div></dialog></div>"""
        root = Path(settings.BASE_DIR)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                for width in (1280, 390):
                    with self.traced_page(browser, "customer-product-picker", width, 820) as page:
                        page.route("**/picker-fixture/", lambda route: route.fulfill(
                            status=200, content_type="text/html", body=fixture))
                        page.route("**/customer-portal/business/1/product/1/?fragment=1",
                                   lambda route: route.fulfill(status=200, content_type="application/json",
                                                               body=json.dumps({"html": fragment})))
                        page.route("**/customer-portal/business/1/product/1/?video=1",
                                   lambda route: route.fulfill(status=200, content_type="video/mp4", body=VIDEO_MP4))
                        page.route("**/picker-availability/?*", lambda route: route.fulfill(
                            status=200, content_type="application/json", body=json.dumps({"available": "100", "quote": False})))
                        sent = []
                        def add(route):
                            sent.append(route.request.post_data)
                            route.fulfill(status=200, content_type="application/json",
                                          body=json.dumps({"count": 1, "message": "Cart updated."}))
                        page.route("**/customer-portal/business/1/cart/change/", add)
                        page.goto(self.live_server_url + "/picker-fixture/")
                        page.add_style_tag(path=root / "static/css/customer-catalog.css")
                        page.add_script_tag(path=root / "static/js/customer-product.js")
                        page.add_script_tag(path=root / "static/js/customer-catalog.js")
                        page.get_by_text("Demo shoes").click()
                        expect(page.locator("#product-dialog")).to_be_visible()
                        player = page.locator("[data-product-video] video")
                        photo = page.locator(".product-quick-photo")
                        expect(player).not_to_be_visible()
                        expect(player).to_have_attribute("preload", "none")
                        expect(photo).to_be_visible()
                        page.locator("[data-product-video] summary").click()
                        expect(player).to_be_visible()
                        expect(photo).not_to_be_visible()
                        self.assertTrue(player.evaluate("(video) => video.paused && !video.autoplay"))
                        page.locator("[data-product-video] summary").click()
                        expect(player).not_to_be_visible()
                        expect(photo).to_be_visible()
                        expect(page.locator('[data-option-key="color"][data-option-value="White"]')).to_be_disabled()
                        page.locator('[data-option-key="size"][data-option-value="36"]').click()
                        expect(page.locator('[data-option-key="color"][data-option-value="Black"]')).to_be_disabled()
                        expect(page.locator('[data-picker-variant]')).to_have_value("12")
                        expect(page.locator('[data-picker-price]')).to_have_text("₱75.00")
                        page.locator("#product-quantity").fill("19")
                        page.locator("[data-picker-plus]").click()
                        expect(page.locator("#product-quantity")).to_have_value("20")
                        expect(page.locator("[data-picker-subtotal]")).to_have_text("₱1,500.00")
                        add_button = page.get_by_role("button", name="Add to cart")
                        expect(add_button).to_be_enabled()
                        # Simulate a slow network: the second activation arrives
                        # before the first request returns and must not be sent.
                        page.evaluate("""() => {
                            const fetchOriginal = window.fetch.bind(window);
                            window.fetch = async (url, options) => {
                                if (options?.method === 'POST') await new Promise(resolve => setTimeout(resolve, 800));
                                return fetchOriginal(url, options);
                            };
                        }""")
                        add_button.evaluate("(button) => { button.click(); button.click(); }")
                        expect(page.get_by_role("button", name="Adding to cart…")).to_be_disabled()
                        expect(page.locator("[data-add-spinner]")).to_be_visible()
                        expect(page.locator("[data-cart-status]")).to_have_text("20 added to cart.")
                        expect(page.get_by_role("button", name="Added to cart")).to_be_disabled()
                        expect(page.locator("#catalog-cart-count")).to_have_text("1")
                        self.assertEqual(len(sent), 1)
                        self.assertIn('name="listing"\r\n\r\n12', sent[0])
                        self.assertIn('name="quantity"\r\n\r\n20', sent[0])
                        expect(page.locator("#product-dialog")).not_to_be_visible()
                        self.assertEqual(len(sent), 1)
            finally:
                browser.close()

    def test_catalog_editor_required_fields_and_optional_tabs(self):
        from django.template.loader import render_to_string
        from apps.catalog.tests.test_editor_layout import EditorForm

        form = EditorForm(dict(name="Korean Dress Maxi", sku="MAXI-S-RED", selling_price="499",
                               future_required="x", size="S", color="Red", measure_mode="bad"))
        content = render_to_string("catalog/_organized_fields.html", {
            "form": form, "editor_kind": "variant",
        })
        fixture = (
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<style>body{font:14px system-ui;margin:12px}input,select{max-width:100%;box-sizing:border-box}</style>'
            '<form>' + content + '</form>'
        )
        root = Path(settings.BASE_DIR)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                for width in (1280, 390):
                    with self.traced_page(browser, "catalog-editor", width, 820) as page:
                        page.route("**/editor-fixture/", lambda route: route.fulfill(
                            status=200, content_type="text/html", body=fixture))
                        page.goto(self.live_server_url + "/editor-fixture/")
                        page.add_style_tag(path=root / "static/css/catalog-editor.css")
                        page.add_script_tag(path=root / "static/js/catalog-editor.js")
                        expect(page.locator("#id_name")).to_be_visible()
                        expect(page.locator("#id_sku")).to_be_visible()
                        expect(page.locator("#id_selling_price")).to_be_visible()
                        expect(page.locator("#catalog-tab-selling")).to_have_attribute("aria-selected", "true")
                        expect(page.locator("#id_measure_mode")).to_be_visible()
                        expect(page.locator("#id_size")).not_to_be_visible()
                        page.get_by_role("tab", name="Size & color").click()
                        expect(page.locator("#id_size")).to_have_value("S")
                        page.locator("#id_size").fill("M")
                        page.locator("#id_color").fill("Blue")
                        page.locator("#catalog-tab-attributes").focus()
                        page.locator("#catalog-tab-attributes").press("ArrowRight")
                        expect(page.locator("#catalog-tab-selling")).to_have_attribute("aria-selected", "true")
                        page.get_by_role("tab", name="Size & color").click()
                        expect(page.locator("#id_size")).to_have_value("M")
                        expect(page.locator("#id_color")).to_have_value("Blue")
                        page.locator('.catalog-editor-errors a[href="#id_measure_mode"]').click()
                        expect(page.locator("#catalog-tab-selling")).to_have_attribute("aria-selected", "true")
                        expect(page.locator("#id_measure_mode")).to_be_focused()
                        # Inactive panels remain part of a single submission.
                        self.assertEqual(page.locator("form").evaluate(
                            "(form) => new FormData(form).get('color')"), "Blue")
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"))
            finally:
                browser.close()
