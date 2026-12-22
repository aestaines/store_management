from django.test import SimpleTestCase
from django.urls import reverse

from apps.core.page_registry import Page, PAGES, build_indexes, page_for_route
from apps.reports.registry import BY_SLUG


class PageRegistryTests(SimpleTestCase):
    def test_dashboard(self):
        self.assertEqual(page_for_route("dashboard:index").key, "dashboard.home")
        self.assertIsNone(page_for_route("dashboard:unknown"))

    def test_report_coverage(self):
        registered = {page.slug for page in PAGES if page.slug is not None}
        self.assertEqual(registered, set(BY_SLUG))
        for slug in registered:
            self.assertEqual(page_for_route("reports:report", slug=slug).key, "reports." + slug)
            self.assertTrue(reverse("reports:report", kwargs={"slug": slug}))
        self.assertIsNone(page_for_route("reports:report"))
        self.assertIsNone(page_for_route("reports:report", slug="unknown"))

    def test_duplicate_key(self):
        with self.assertRaises(ValueError):
            build_indexes((PAGES[0], PAGES[0]))

    def test_duplicate_route(self):
        with self.assertRaises(ValueError):
            build_indexes((PAGES[0], Page("other", "module", "Other", PAGES[0].routes)))

    def test_ambiguous_dynamic_route(self):
        generic = Page("generic", "module", "Generic", ("reports:report",))
        report = page_for_route("reports:report", slug="sales-summary")
        for pages in ((generic, report), (report, generic)):
            with self.assertRaises(ValueError):
                build_indexes(pages)

    def test_catalog_page_family(self):
        for route in ("product_list", "product_create", "product_edit", "product_export", "variant_edit"):
            self.assertEqual(page_for_route("catalog:" + route).key, "catalog.products")
        self.assertEqual(page_for_route("catalog:category_edit").key, "settings.catalog.categories")
        self.assertIsNone(page_for_route("catalog:api_variant_search"))
        self.assertIsNone(page_for_route("catalog:conversion_delete"))

    def test_inventory_page_boundaries(self):
        self.assertEqual(page_for_route("inventory:transfer_create").key, "inventory.transfers")
        self.assertEqual(page_for_route("inventory:adjust").key, "inventory.adjustments")
        self.assertEqual(page_for_route("inventory:expiry_export").key, "inventory.expiry")
