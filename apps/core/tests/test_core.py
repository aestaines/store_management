import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from django.test import RequestFactory, SimpleTestCase

from apps.core.navigation import build_navigation
from apps.core.tables import Column, render_cell
from apps.core.testing import RoleTestCase
from apps.core.utils import day_start, next_day_start, paginate, parse_date, short_user_agent


class TableBadgeTests(SimpleTestCase):
    def test_active_status_uses_compact_green_badge(self):
        html = str(render_cell(SimpleNamespace(is_active=True), Column("Status", "is_active", "bool")))
        self.assertIn('class="badge text-bg-success"', html)
        self.assertIn("Active", html)

    def test_inactive_status_uses_secondary_badge(self):
        html = str(render_cell(SimpleNamespace(is_active=False), Column("Status", "is_active", "bool")))
        self.assertIn('class="badge text-bg-secondary"', html)
        self.assertIn("Inactive", html)

    def test_setting_uses_compact_green_and_gray_badges(self):
        enabled = str(render_cell(SimpleNamespace(enabled=True), Column("Expiry tracking", "enabled", "setting")))
        disabled = str(render_cell(SimpleNamespace(enabled=False), Column("Expiry tracking", "enabled", "setting")))
        self.assertIn('class="badge text-bg-success">On</span>', enabled)
        self.assertIn('class="badge text-bg-secondary">Off</span>', disabled)

    def test_stock_and_unit_render_as_separate_badges(self):
        product = SimpleNamespace(
            stock_total=Decimal("8"),
            reorder_level=Decimal("5"),
            base_unit=SimpleNamespace(abbreviation="pcs"),
        )
        html = str(render_cell(product, Column("Stock", "stock_total", "stock", suffix="base_unit.abbreviation")))
        self.assertIn("text-bg-success-subtle", html)
        self.assertIn(">8</span>", html)
        self.assertIn('class="badge text-bg-light border text-secondary-emphasis">pcs</span>', html)

    def test_low_and_out_of_stock_use_warning_and_danger_badges(self):
        low = SimpleNamespace(stock_total=Decimal("3"), reorder_level=Decimal("5"), base_unit=SimpleNamespace(abbreviation="pcs"))
        out = SimpleNamespace(stock_total=Decimal("0"), reorder_level=Decimal("5"), base_unit=SimpleNamespace(abbreviation="pcs"))
        self.assertIn("text-bg-warning-subtle", str(render_cell(low, Column("Stock", "stock_total", "stock", suffix="base_unit.abbreviation"))))
        self.assertIn("text-bg-danger-subtle", str(render_cell(out, Column("Stock", "stock_total", "stock", suffix="base_unit.abbreviation"))))

    def test_tax_types_use_distinct_semantic_colors(self):
        class Product:
            tax_type = "vat"

            def get_tax_type_display(self):
                return "VAT (taxable)"

        html = str(render_cell(Product(), Column("Tax type", "get_tax_type_display", "tax_type")))
        self.assertIn("text-bg-info", html)
        self.assertIn("VAT (taxable)", html)


    def test_product_image_renders_as_accessible_preview_button(self):
        image = SimpleNamespace(name="products/item.jpg", url="/media/products/item.jpg")
        product = SimpleNamespace(name="Sample product", image=image)
        html = str(render_cell(product, Column("Image", "image", "image")))
        self.assertIn('data-bs-target="#productImagePreviewModal"', html)
        self.assertIn('data-image-url="/media/products/item.jpg"', html)
        self.assertIn('alt="Sample product"', html)
        self.assertIn('class="table-product-image"', html)

    def test_product_without_image_uses_placeholder(self):
        product = SimpleNamespace(name="No image", image=None)
        html = str(render_cell(product, Column("Image", "image", "image")))
        self.assertIn("table-product-image-placeholder", html)
        self.assertNotIn("data-bs-toggle", html)


class UtilsTests(SimpleTestCase):
    def test_parse_date(self):
        self.assertEqual(parse_date("2026-03-09"), dt.date(2026, 3, 9))
        self.assertIsNone(parse_date("not-a-date"))
        self.assertIsNone(parse_date(""))

    def test_day_bounds_cover_one_day(self):
        d = dt.date(2026, 3, 9)
        self.assertEqual(next_day_start(d) - day_start(d), dt.timedelta(days=1))

    def test_short_user_agent(self):
        chrome_win = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
        self.assertEqual(short_user_agent(chrome_win), "Chrome on Windows")
        edge = chrome_win + " Edg/120.0"
        self.assertEqual(short_user_agent(edge), "Edge on Windows")
        self.assertEqual(short_user_agent(""), "Browser on unknown OS")

    def test_paginate_keeps_filters_in_querystring(self):
        request = RequestFactory().get("/x/", {"q": "abc", "page": "2"})
        page_obj, qs = paginate(request, list(range(45)), per_page=20)
        self.assertEqual(page_obj.number, 2)
        self.assertEqual(qs, "q=abc")


class NavigationTests(RoleTestCase):
    def labels(self, user):
        return [i["label"] for i in build_navigation(user, "dashboard:index") if i["type"] == "link"]

    def test_cashier_sees_selling_tools_only(self):
        labels = self.labels(self.cashier)
        for expected in ("Dashboard", "POS Terminal", "Help & FAQ", "Transactions", "Products", "Customers"):
            self.assertIn(expected, labels)
        for hidden in ("Platform Users", "Platform Roles & permissions", "Platform Login history", "Settings", "Audit logs", "Reports", "Purchase orders", "Stock adjustments", "Expenses", "Suppliers"):
            self.assertNotIn(hidden, labels)

    def test_owner_sees_administration(self):
        labels = self.labels(self.owner)
        for expected in ("Dashboard", "Settings", "Audit logs"):
            self.assertIn(expected, labels)

        for hidden in ("Platform Users", "Platform Roles & permissions", "Platform Login history"):
            self.assertNotIn(hidden, labels)
            self.assertIn(hidden, self.labels(self.superuser))

    def test_manager_cannot_see_platform_users_or_settings(self):
        labels = self.labels(self.manager)
        self.assertNotIn("Platform Users", labels)
        self.assertNotIn("Settings", labels)
        self.assertNotIn("Audit logs", labels)

    def test_active_flag(self):
        nav = build_navigation(self.superuser, "accounts:user_edit")
        active = [i["label"] for i in nav if i["type"] == "link" and i["active"]]
        self.assertEqual(active, ["Platform Users"])


class HelpCenterViewTests(RoleTestCase):
    def test_help_center_requires_login(self):
        response = self.client.get("/core/help/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response.url)

    def test_cashier_can_access_help_center_and_read_verified_topics(self):
        self.client.force_login(self.cashier)
        response = self.client.get("/core/help/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Help &amp; FAQ")
        sections = response.context["sections"]
        self.assertEqual(len(sections), len({part["id"] for part in sections}))
        for part in sections:
            self.assertContains(response, f'href="#{part["id"]}"')
        for phrase in ("split cash", "cash drawer", "Total quantity on the receipt"):
            self.assertContains(response, phrase)
        for phrase in ("partial delivery", "110 labels", "Product profitability", "Regulatory approvals and invoice series"):
            self.assertNotContains(response, phrase)

    def test_guides_retain_the_complete_reference_material(self):
        from apps.core.help_registry import guides
        response = " ".join(str(chapter) for _, _, chapters in guides() for chapter in chapters)
        for phrase in ("partial delivery", "110 labels", "split cash", "cash drawer", "Product profitability"):
            self.assertIn(phrase, response)
        self.assertIn("Product prices include VAT", response)
        self.assertIn("Total quantity on the receipt", response)
        self.assertIn("Regulatory approvals and invoice series", response)
        self.assertIn("What do the colors in the Regulatory Approval expiry column mean?", response)
        self.assertIn("process_expired_regulatory_approvals", response)
        self.assertIn("scheduled to run daily", response)
        self.assertIn("Does the system apply a grace period after an approval expires?", response)
