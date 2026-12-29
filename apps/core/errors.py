from django.conf import settings
from django.http import HttpResponseNotFound, JsonResponse
from django.template.loader import render_to_string
from django.utils.cache import add_never_cache_headers


def page_not_found(request, exception=None):
    if (request.content_type == "application/json"
            or request.get_preferred_type(["text/html", "application/json"]) == "application/json"):
        response = JsonResponse({"error": "Page not found."}, status=404)
    else:
        user = getattr(request, "user", None)
        signed_in = bool(user and user.is_authenticated)
        view = getattr(request.resolver_match, "view_name", "")
        # Avoid building workspace navigation for unresolved or inaccessible routes.
        response = HttpResponseNotFound(render_to_string("404.html", {
            "app_name": settings.APP_NAME,
            "signed_in": signed_in,
            "product_page": signed_in and view.startswith("catalog:product_"),
            "appearance": getattr(user, "appearance", None) if signed_in else None,
        }))
    add_never_cache_headers(response)
    return response


class FriendlyNotFoundMiddleware:
    """Django bypasses handler404 in DEBUG, including for missing model instances."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (settings.DEBUG and response.status_code == 404
                and response.get("Content-Type", "").startswith("text/html")):
            return page_not_found(request)
        return response
