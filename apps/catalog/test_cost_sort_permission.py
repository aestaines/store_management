from unittest.mock import Mock

from django.test import RequestFactory, SimpleTestCase

from apps.catalog.views import _sort_product_queryset


class CostSortPermissionTests(SimpleTestCase):
    def request(self, allowed):
        request = RequestFactory().get("/catalog/products/", {"sort": "cost"})
        request.user = Mock()
        request.user.has_perm.return_value = allowed
        return request

    def test_unauthorized_cost_sort_falls_back_to_name(self):
        request = self.request(False)
        queryset = Mock()
        _, key, direction = _sort_product_queryset(request, queryset)
        self.assertEqual((key, direction), ("name", "asc"))
        queryset.annotate.assert_not_called()
        request.user.has_perm.assert_called_with("accounts.view_cost_price")

    def test_authorized_cost_sort_remains_available(self):
        request = self.request(True)
        queryset = Mock()
        _, key, direction = _sort_product_queryset(request, queryset)
        self.assertEqual((key, direction), ("cost", "asc"))
        queryset.annotate.assert_called_once()
