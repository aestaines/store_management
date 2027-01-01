from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve, reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User, BusinessEntityStaffMembership, UserStoreAssignment, BusinessEntityMembership
from apps.core.entitlements import ModuleStatus
from apps.core.models import RegisteredModule, RegisteredPage, PageRoute, AdministratorPageGrant
from apps.core.page_navigation import build_page_navigation
from apps.organization.models import JobPosition, PersonnelPositionAssignment, JobPositionPageAccess, PersonnelPageOverride
from apps.stores.models import Store
from apps.stores.workspace import KEY
from .page_pilot import index


@patch("apps.core.page_authorization.module_status", return_value=ModuleStatus(True, "ready"))
class DashboardPilotIntegrationTests(TestCase):
    def setUp(self):
        owner = User.objects.create_user(username="pilot-owner", email="owner@example.test")
        self.owner = owner
        self.worker = User.objects.create_user(username="pilot-worker", email="worker@example.test")
        business = create_business_entity(owner=owner, code="PILOT", registered_name="Pilot")
        self.branch = Store.objects.create(name="Main", code="MAIN", business_entity=business)
        self.worker.store = self.branch
        self.worker.save(update_fields=["store"])
        UserStoreAssignment.objects.update_or_create(user=self.worker, store=self.branch,
                                                     defaults={"is_active": True})
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=business, user=self.worker, created_by=owner, employee_id="EMP001",
            lifecycle_status="active", is_active=True, restricted_login=True)
        position = JobPosition.objects.create(business_entity=business, code="cashier", title="Cashier")
        PersonnelPositionAssignment.objects.create(membership=self.member, position=position)
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform",
                                                  definition={}, available=True, enabled=True)
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module,
                                                  label="Dashboard", is_active=True)
        PageRoute.objects.create(page=self.page, route_name="dashboard:index")
        self.grant = JobPositionPageAccess.objects.create(position=position, page=self.page, is_allowed=True)

    def request(self):
        path = reverse("dashboard:index")
        request = RequestFactory().get(path)
        request.user = self.worker
        request.session = {KEY: self.branch.pk}
        request.resolver_match = resolve(path)
        return request

    def assert_consistent(self, allowed):
        nav = build_page_navigation(actor=self.worker, branch=self.branch,
                                    reviewed_routes=("dashboard:index",))
        self.assertEqual(bool(nav), allowed)
        with patch("apps.dashboard.page_pilot.render", return_value=HttpResponse("OK")) as render:
            if allowed:
                self.assertEqual(index(self.request()).status_code, 200)
                render.assert_called_once()
            else:
                with self.assertRaises(PermissionDenied):
                    index(self.request())
                render.assert_not_called()

    @override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=True, PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_setup_branch_cannot_replace_operational_selection(self, status):
        from apps.stores.business_workspace_session import select_workspace

        self.login_workspace(self.worker)
        session = self.client.session
        business_id = self.branch.business_entity_id
        select_workspace(self.worker, session, business_id=business_id)
        session.save()
        url = reverse("dashboard:index")
        self.assertEqual(self.client.get(url, {"branch": self.branch.pk}).status_code, 403)
        session = self.client.session
        select_workspace(self.worker, session, business_id=business_id, branch_id=self.branch.pk)
        session.save()
        self.assertContains(self.client.get(url), self.branch.code)
        self.grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_grant_override_revocation_and_suspension(self, status):
        self.assert_consistent(True)
        override = PersonnelPageOverride.objects.create(membership=self.member, page=self.page, decision="deny")
        self.assert_consistent(False)
        override.delete()
        self.assert_consistent(True)
        self.grant.is_allowed = False
        self.grant.save(update_fields=["is_allowed"])
        self.assert_consistent(False)
        self.grant.is_allowed = True
        self.grant.save(update_fields=["is_allowed"])
        status.return_value = ModuleStatus(False, "suspended")
        self.assert_consistent(False)
        status.return_value = ModuleStatus(True, "ready")
        self.assert_consistent(True)
        self.page.is_active = False
        self.page.save(update_fields=["is_active"])
        self.assert_consistent(False)

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_live_dashboard_permission_revocation(self, status):
        self.client.force_login(self.worker)
        session = self.client.session
        session[KEY] = self.branch.pk
        session.save()
        url = reverse("dashboard:index")
        with patch("apps.dashboard.page_pilot.render", return_value=HttpResponse("Pilot dashboard")) as render:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Pilot dashboard")
            render.assert_called_once()
            self.grant.is_allowed = False
            self.grant.save(update_fields=["is_allowed"])
            response = self.client.get(url)
            self.assertEqual(response.status_code, 403)
            render.assert_called_once()

    def login_workspace(self, user):
        self.client.force_login(user)
        session = self.client.session
        session[KEY] = self.branch.pk
        session.save()

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_owner_and_administrator_http_access(self, status):
        url = reverse("dashboard:index")
        admin = User.objects.create_user(username="pilot-admin", email="admin@example.test")
        membership = BusinessEntityMembership.objects.create(
            business_entity=self.branch.business_entity, user=admin, role="administrator", is_active=True)
        UserStoreAssignment.objects.update_or_create(user=admin, store=self.branch,
                                                     defaults={"is_active": True})
        with patch("apps.dashboard.page_pilot.render", return_value=HttpResponse("Pilot dashboard")):
            self.login_workspace(self.owner)
            self.assertContains(self.client.get(url), "Pilot dashboard")
            self.login_workspace(admin)
            self.assertEqual(self.client.get(url).status_code, 403)
            grant = AdministratorPageGrant.objects.create(membership=membership, page=self.page)
            self.assertContains(self.client.get(url), "Pilot dashboard")
            grant.delete()
            self.assertEqual(self.client.get(url).status_code, 403)

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_platform_dashboard_stays_legacy(self, status):
        platform = User.objects.create_superuser(username="pilot-platform", email="platform@example.test", password="test-password")
        self.login_workspace(platform)
        with patch("apps.dashboard.dispatch.views.index", return_value=HttpResponse("Platform dashboard")) as legacy:
            with patch("apps.dashboard.dispatch.page_pilot.index") as pilot:
                self.assertContains(self.client.get(reverse("dashboard:index")), "Platform dashboard")
                legacy.assert_called_once()
                pilot.assert_not_called()

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_foreign_workspace_denied(self, status):
        other = User.objects.create_user(username="pilot-foreign", email="foreign@example.test")
        foreign = create_business_entity(owner=other, code="FOREIGN", registered_name="Foreign")
        branch = Store.objects.create(name="Foreign branch", code="FOREIGN", business_entity=foreign)
        self.login_workspace(self.worker)
        session = self.client.session
        session[KEY] = branch.pk
        session.save()
        with patch("apps.dashboard.page_pilot.render") as render:
            self.assertEqual(self.client.get(reverse("dashboard:index")).status_code, 403)
            render.assert_not_called()

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_rendered_dashboard_and_sidebar(self, status):
        self.login_workspace(self.worker)
        url = reverse("dashboard:index")
        response = self.client.get(url)
        self.assertContains(response, "Current workspace")
        self.assertContains(response, self.branch.name)
        self.assertTemplateUsed(response, "dashboard/page_pilot.html")
        self.assertTrue(any(link.get("href") == url for link in response.context["nav"]))
        self.grant.is_allowed = False
        self.grant.save(update_fields=["is_allowed"])
        self.assertEqual(self.client.get(url).status_code, 403)
        response = self.client.get(reverse("accounts:profile"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(any(link.get("href") == url for link in response.context["nav"]))

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=False)
    def test_disabled_pilot_preserves_legacy_dispatch_and_grants(self, status):
        self.login_workspace(self.owner)
        url = reverse("dashboard:index")
        with patch("apps.dashboard.dispatch.views.index", return_value=HttpResponse("Legacy dashboard")) as legacy:
            with patch("apps.dashboard.dispatch.page_pilot.index") as pilot:
                self.assertContains(self.client.get(url), "Legacy dashboard")
                legacy.assert_called_once()
                pilot.assert_not_called()
        self.grant.refresh_from_db()
        self.assertTrue(self.grant.is_allowed)
        with self.settings(PAGE_DASHBOARD_PILOT_ENABLED=True):
            self.login_workspace(self.worker)
            self.assertTemplateUsed(self.client.get(url), "dashboard/page_pilot.html")

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_dashboard_does_not_query_operational_records(self, status):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        self.login_workspace(self.worker)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/page_pilot.html")
        forbidden_prefixes = ("sales_", "inventory_", "expenses_", "purchases_", "catalog_")
        operational_queries = [
            query["sql"] for query in queries.captured_queries
            if any(prefix in query["sql"].lower() for prefix in forbidden_prefixes)
        ]
        self.assertEqual(operational_queries, [])

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_dashboard_preserves_legacy_navigation_state(self, status):
        self.login_workspace(self.worker)
        from apps.accounts.operational_access import resolve as resolve_legacy
        with patch("apps.accounts.operational_access.resolve", wraps=resolve_legacy) as legacy:
            response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.status_code, 200)
        legacy.assert_called()
        self.assertEqual(response.context["employment"]["branch"].pk, self.branch.pk)
        self.assertEqual(response.context["employment"]["live"],
                         resolve_legacy(self.member)["live"])
        profile = self.client.get(reverse("accounts:profile"))
        self.assertEqual(profile.status_code, 200)
        dashboard_links = {link["href"] for link in response.context["nav"] if "href" in link}
        profile_links = {link["href"] for link in profile.context["nav"] if "href" in link}
        self.assertEqual(dashboard_links, profile_links)

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_personnel_landing_follows_page_permission(self, status):
        from apps.accounts.operational_access import landing
        self.assertEqual(landing(self.worker), "dashboard:index")
        self.grant.is_allowed = False
        self.grant.save(update_fields=["is_allowed"])
        self.assertEqual(landing(self.worker), "accounts:profile")
        self.grant.is_allowed = True
        self.grant.save(update_fields=["is_allowed"])
        override = PersonnelPageOverride.objects.create(
            membership=self.member, page=self.page, decision="deny")
        self.assertEqual(landing(self.worker), "accounts:profile")
        override.delete()
        self.assertEqual(landing(self.worker), "dashboard:index")
        status.return_value = ModuleStatus(False, "suspended")
        self.assertEqual(landing(self.worker), "accounts:profile")

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=False)
    def test_personnel_landing_ignores_pilot_grants_when_disabled(self, status):
        from apps.accounts.operational_access import landing
        self.assertEqual(landing(self.worker), "accounts:profile")

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_business_default_login_destination(self, status):
        from apps.accounts.views import LoginView
        admin = User.objects.create_user(username="landing-admin")
        membership = BusinessEntityMembership.objects.create(
            business_entity=self.branch.business_entity, user=admin,
            role="administrator", is_active=True)
        UserStoreAssignment.objects.update_or_create(
            user=admin, store=self.branch, defaults={"is_active": True})

        def destination(user, selected=True):
            request = RequestFactory().get(reverse("accounts:profile"))
            request.user = user
            request.session = {KEY: self.branch.pk} if selected else {}
            view = LoginView()
            view.setup(request)
            return view.get_default_redirect_url()

        self.assertEqual(destination(self.owner), reverse("dashboard:index"))
        self.assertEqual(destination(admin), reverse("accounts:business_user_list"))
        grant = AdministratorPageGrant.objects.create(membership=membership, page=self.page)
        self.assertEqual(destination(admin), reverse("dashboard:index"))
        grant.delete()
        self.assertEqual(destination(admin), reverse("accounts:business_user_list"))
        self.assertEqual(destination(self.owner, selected=False),
                         reverse("accounts:business_user_list"))

    @override_settings(PAGE_DASHBOARD_PILOT_ENABLED=True)
    def test_workspace_switch_respects_page_grants(self, status):
        from apps.stores.workspace import switch
        from django.http import Http404

        def change(value):
            request = RequestFactory().post("/", {"branch": value})
            request.user = self.worker
            request.session = {}
            return switch(request)

        self.assertEqual(change(str(self.branch.pk)).url, reverse("dashboard:index"))
        self.grant.is_allowed = False
        self.grant.save(update_fields=["is_allowed"])
        self.assertEqual(change(str(self.branch.pk)).url, reverse("accounts:profile"))
        self.grant.is_allowed = True
        self.grant.save(update_fields=["is_allowed"])
        status.return_value = ModuleStatus(False, "suspended")
        self.assertEqual(change(str(self.branch.pk)).url, reverse("accounts:profile"))
        with self.assertRaises(Http404):
            change("invalid")
