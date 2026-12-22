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
        for pages in ((generic, PAGES[2]), (PAGES[2], generic)):
            with self.assertRaises(ValueError):
                build_indexes(pages)
