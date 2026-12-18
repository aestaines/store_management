from django.test import SimpleTestCase, RequestFactory
from apps.core.utils import listing_pagination


class ListingPaginationTests(SimpleTestCase):
    def test_allowed_sizes_and_filter_preservation(self):
        for size in (10, 25, 50, 100):
            request = RequestFactory().get("/", {"per_page": size, "page": 2, "q": "staff"})
            result = listing_pagination(request, list(range(250)))
            self.assertEqual(result["per_page"], size)
            self.assertEqual(result["page_obj"].number, 2)
            self.assertEqual(len(result["page_obj"]), size)
            self.assertIn("q=staff", result["querystring"])
            self.assertIn("per_page=" + str(size), result["querystring"])
            self.assertNotIn("&page=", result["querystring"])
            self.assertIn(2, result["page_range"])

    def test_invalid_size_and_empty_listing(self):
        for size in ("0", "-1", "100000", "invalid", ""):
            result = listing_pagination(RequestFactory().get("/", {"per_page": size}), [])
            self.assertEqual(result["per_page"], 10)
            self.assertEqual(result["page_obj"].start_index(), 0)
            self.assertEqual(result["page_obj"].end_index(), 0)
