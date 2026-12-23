from unittest.mock import patch

from django.test import RequestFactory, TestCase
from django.urls import resolve, reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.stores.models import Store
from apps.stores.workspace import KEY
from .effective_permissions import GrantDecision
from .page_request_access import resolve_branch_request_access


class PageRequestAccessTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        other = User.objects.create_user(username="other", email="other@example.test")
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        foreign = create_business_entity(owner=other, code="TWO", registered_name="Two")
        self.branch = Store.objects.create(name="Main", code="ONE", business_entity=self.business)
        self.foreign = Store.objects.create(name="Other", code="TWO", business_entity=foreign)

    def request(self, branch):
        path = reverse("dashboard:index")
        request = RequestFactory().get(path, {"business_id": self.foreign.business_entity_id, "branch_id": self.foreign.pk})
        request.user = self.owner
        request.session = {KEY: branch.pk}
        request.resolver_match = resolve(path)
        return request

    @patch("apps.core.page_request_access.resolve_page_route_access", return_value=GrantDecision(True, "test"))
    def test_valid_workspace_ignores_query_scope(self, guard):
        self.assertTrue(resolve_branch_request_access(self.request(self.branch)).granted)
        guard.assert_called_once_with(actor=self.owner, business_id=self.business.pk,
                                      branch_id=self.branch.pk, route_name="dashboard:index", slug=None)

    @patch("apps.core.page_request_access.resolve_page_route_access")
    def test_foreign_and_inactive_workspace_denied(self, guard):
        self.assertFalse(resolve_branch_request_access(self.request(self.foreign)).granted)
        self.branch.is_active = False
        self.branch.save()
        self.assertFalse(resolve_branch_request_access(self.request(self.branch)).granted)
        guard.assert_not_called()

    @patch("apps.core.page_request_access.resolve_page_route_access")
    def test_missing_route_and_platform_denied(self, guard):
        request = self.request(self.branch)
        request.resolver_match = None
        self.assertFalse(resolve_branch_request_access(request).granted)
        request = self.request(self.branch)
        request.user = User.objects.create_user(username="platform", email="platform@example.test", is_superuser=True)
        self.assertFalse(resolve_branch_request_access(request).granted)
        guard.assert_not_called()
