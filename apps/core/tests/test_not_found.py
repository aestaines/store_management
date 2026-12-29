from django.http import JsonResponse
from django.test import SimpleTestCase, override_settings
from django.urls import path, reverse

from config.urls import handler404, urlpatterns as routes  # noqa: F401


def explicit_error(request):
    return JsonResponse({"error": "Unknown item"}, status=404)


urlpatterns = [path("explicit-error/", explicit_error), *routes]


@override_settings(ROOT_URLCONF=__name__)
class NotFoundTests(SimpleTestCase):
    def test_unknown_address(self):
        for debug in (True, False):
            with self.settings(DEBUG=debug):
                response = self.client.get("/missing-path/?token=private-value")
                self.assertContains(response, "Page not found", status_code=404)
                self.assertContains(response, reverse("accounts:login"), status_code=404)
                for detail in ("URLconf", "private-value", "missing-path"):
                    self.assertNotContains(response, detail, status_code=404)
                self.assertIn("no-store", response["Cache-Control"])

    def test_json_client(self):
        for debug in (True, False):
            with self.settings(DEBUG=debug):
                response = self.client.get("/missing-path/", HTTP_ACCEPT="application/json")
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json(), {"error": "Page not found."})

    @override_settings(DEBUG=True)
    def test_existing_json_response_is_preserved(self):
        self.assertEqual(self.client.get("/explicit-error/").json(), {"error": "Unknown item"})

    @override_settings(DEBUG=True)
    def test_missing_slash_still_redirects(self):
        self.assertRedirects(self.client.get("/features"), "/features/", status_code=301,
                             fetch_redirect_response=False)
