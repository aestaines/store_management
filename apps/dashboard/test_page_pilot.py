from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve, reverse

from apps.core.effective_permissions import GrantDecision
from .page_pilot import index


class DashboardPagePilotTests(SimpleTestCase):
    def request(self, method="get"):
        path = reverse("dashboard:index")
        request = getattr(RequestFactory(), method)(path)
        request.resolver_match = resolve(path)
        return request

    @patch("apps.dashboard.page_pilot.render", return_value=HttpResponse("OK"))
    @patch("apps.dashboard.page_pilot.current")
    @patch("apps.dashboard.page_pilot.resolve_branch_request_access",
           return_value=GrantDecision(True, "position_grant"))
    def test_allowed_context_is_minimal(self, guard, workspace, render):
        workspace.return_value = SimpleNamespace(name="Selected branch", code="SECOND")
        request = self.request()
        response = index(request)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        guard.assert_called_once_with(request)
        render.assert_called_once_with(request, "dashboard/page_pilot.html",
                                       {"branch_name": "Selected branch", "branch_code": "SECOND"})

    @patch("apps.dashboard.page_pilot.current")
    @patch("apps.dashboard.page_pilot.resolve_branch_request_access",
           return_value=GrantDecision(False, "no_page_grant"))
    def test_denied_request_never_reads_workspace(self, guard, workspace):
        with self.assertRaises(PermissionDenied):
            index(self.request())
        workspace.assert_not_called()

    @patch("apps.dashboard.page_pilot.resolve_branch_request_access")
    def test_wrong_route_and_unsafe_method(self, guard):
        request = self.request()
        request.resolver_match = None
        with self.assertRaises(PermissionDenied):
            index(request)
        self.assertEqual(index(self.request("post")).status_code, 405)
        guard.assert_not_called()

    @patch("apps.dashboard.page_pilot.current", return_value=None)
    @patch("apps.dashboard.page_pilot.resolve_branch_request_access",
           return_value=GrantDecision(True, "owner_page"))
    def test_missing_workspace_denied(self, guard, workspace):
        with self.assertRaises(PermissionDenied):
            index(self.request())
