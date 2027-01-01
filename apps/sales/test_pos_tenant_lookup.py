from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from apps.sales import views


class PosTenantLookupTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.business = object()
        self.store = SimpleNamespace(business_entity=self.business, business_entity_id=1)
        self.warehouse = object()
        self.foreign = SimpleNamespace(product=SimpleNamespace(business_entity_id=2))
        self.own = SimpleNamespace(product=SimpleNamespace(business_entity_id=1))

    def test_lookup_rejects_foreign_variant(self):
        request = self.factory.get("/", {"code": "TEST"})
        request.user = object()
        with patch.object(views, "pos_location", return_value=(self.store, self.warehouse)), patch.object(
            views, "find_variant_by_code", return_value=self.foreign
        ) as lookup:
            response = views.api_lookup.__wrapped__(request)
        self.assertEqual(response.status_code, 404)
        lookup.assert_called_once_with("TEST", business_entity=self.business)

    def test_search_excludes_foreign_variant(self):
        request = self.factory.get("/", {"q": "TEST"})
        request.user = object()
        with patch.object(views, "pos_location", return_value=(self.store, self.warehouse)), patch.object(
            views, "search_variants", return_value=[self.own, self.foreign]
        ) as search, patch.object(views, "variant_json", return_value={"id": 1}) as serialize:
            response = views.api_search.__wrapped__(request)
        self.assertEqual(response.status_code, 200)
        search.assert_called_once_with("TEST", field="all", limit=10, business_entity=self.business, pos_menu=True)
        serialize.assert_called_once_with(self.own, self.store, self.warehouse)
