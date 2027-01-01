from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    BusinessEntityMembership, BusinessEntityStaffMembership, User, UserStoreAssignment,
)
from apps.accounts.views import LoginView

from .business_workspace import businesses, branches, business_context_businesses
from .business_workspace_entry import login_destination
from .business_workspace_session import KEY, require_workspace
from .models import BusinessEntity, POSTerminal, Store
from .workspace import KEY as BRANCH_KEY


@override_settings(
    ERP_BUSINESS_WORKSPACE_ENABLED=True,
    OTP_LOGIN_INTEGRATION_ENABLED=False,
    ERP_CATALOG_PRODUCTS_PILOT_ENABLED=False,
    ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=False,
    PAGE_DASHBOARD_PILOT_ENABLED=False,
)
class BusinessWorkspaceEntryTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            username="entry-owner", email="entry-owner@example.test", password="test-password",
        )
        self.other = User.objects.create_user(username="entry-other", email="entry-other@example.test")
        self.worker = User.objects.create_user(username="entry-worker", email="entry-worker@example.test")
        self.a = create_business_entity(owner=self.owner, code="ENTRYA", registered_name="Entry Business A")
        self.b = create_business_entity(owner=self.owner, code="ENTRYB", registered_name="Entry Business B")
        self.foreign = create_business_entity(owner=self.other, code="ENTRYF", registered_name="Entry Foreign")
        self.branch = Store.objects.create(name="Entry Main", code="ENTRYA1", business_entity=self.a)
        self.other_branch = Store.objects.create(name="Entry Other", code="ENTRYB1", business_entity=self.b)
        self.foreign_branch = Store.objects.create(name="Entry Foreign Main", code="ENTRYF1", business_entity=self.foreign)
        UserStoreAssignment.objects.update_or_create(user=self.owner, store=self.branch, defaults={"is_active": True})
        self.owner.store = self.branch
        self.owner.save(update_fields=["store"])
        self.home = reverse("stores:business_workspace_home")
        self.choose = reverse("stores:business_workspace_choose")
        self.select = reverse("stores:business_workspace_select")
        self.switch = reverse("stores:workspace_switch")
        self.search = reverse("stores:workspace_search")

    def choose_a(self):
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.post(self.select, {"business": self.a.pk}), self.home,
                             fetch_redirect_response=False)

    def test_password_login_goes_to_business_choice_even_with_next(self):
        response = self.client.post(reverse("accounts:login"), {
            "username": self.owner.username, "password": "test-password",
            "next": reverse("dashboard:index"),
        })
        self.assertRedirects(response, self.home, fetch_redirect_response=False)
        self.assertRedirects(self.client.get(self.home), self.choose, fetch_redirect_response=False)
        response = self.client.get(self.choose)
        self.assertContains(response, self.a.registered_name)
        self.assertContains(response, self.b.registered_name)
        self.assertNotContains(response, self.foreign.registered_name)
        self.assertNotIn(KEY, self.client.session)

    def test_single_business_is_entered_without_branch(self):
        self.client.force_login(self.other)
        response = self.client.get(self.home)
        self.assertContains(response, self.foreign.registered_name)
        self.assertEqual(self.client.session[KEY]["business_id"], self.foreign.pk)
        self.assertIsNone(self.client.session[KEY]["branch_id"])
        self.assertNotIn(BRANCH_KEY, self.client.session)

    def test_business_owner_without_stores_can_enter(self):
        self.client.force_login(self.owner)
        Store.objects.filter(pk=self.other_branch.pk).update(is_active=False)
        self.assertEqual(self.client.post(self.select, {"business": self.b.pk}).status_code, 302)
        response = self.client.get(self.home)
        self.assertContains(response, self.b.registered_name)
        self.assertContains(response, "No branches are available")
        self.assertIsNone(self.client.session[KEY]["branch_id"])

    def test_no_business_does_not_infer_from_primary_store(self):
        self.worker.store = self.branch
        self.worker.save(update_fields=["store"])
        self.client.force_login(self.worker)
        self.assertRedirects(self.client.get(self.home), self.choose, fetch_redirect_response=False)
        self.assertContains(self.client.get(self.choose), "You do not have an active business assignment")
        self.assertEqual(self.client.get(self.search).json()["results"], [])
        self.assertEqual(self.client.post(self.select, {"business": self.a.pk}).status_code, 403)
        self.assertNotIn(KEY, self.client.session)

    def test_invalid_business_switch_preserves_valid_context(self):
        self.choose_a()
        original = self.client.session[KEY]
        for payload in (
            {"business": self.foreign.pk}, {"business": "01"},
            {"business": "0"}, {"business": "9223372036854775808"},
            {"business": [self.a.pk, self.b.pk]}, {},
        ):
            self.assertEqual(self.client.post(self.select, payload).status_code, 403)
            self.assertEqual(self.client.session[KEY], original)
        self.assertEqual(self.client.get(self.select).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.select, {"business": self.a.pk}).status_code, 403)

    def test_branch_switch_requires_selected_business_and_clears_on_business_switch(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.switch, {"branch": self.branch.pk}).status_code, 403)
        self.assertEqual(self.client.get(self.search).json()["results"], [])
        self.choose_a()
        self.assertEqual([r["id"] for r in self.client.get(self.search).json()["results"]], [self.branch.pk])
        self.assertEqual(self.client.post(self.switch, {"branch": self.other_branch.pk}).status_code, 404)
        self.assertEqual(self.client.post(self.switch, {"branch": self.branch.pk}).status_code, 302)
        self.assertEqual(self.client.session[KEY]["branch_id"], self.branch.pk)
        revision = self.client.session[KEY]["revision"]
        self.assertEqual(self.client.post(self.select, {"business": self.b.pk}).status_code, 302)
        self.assertIsNone(self.client.session[KEY]["branch_id"])
        self.assertNotIn(BRANCH_KEY, self.client.session)
        with self.assertRaises(PermissionDenied):
            require_workspace(self.owner, self.client.session, revision=revision, require_branch=False)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.store_id, self.branch.pk)

    def test_clear_branch_keeps_business_and_owner_can_select_second_business_branch(self):
        self.choose_a()
        self.assertEqual(self.client.post(self.switch, {"branch": self.branch.pk}).status_code, 302)
        revision = self.client.session[KEY]["revision"]
        self.assertEqual(self.client.post(self.switch, {"branch": ""}).status_code, 302)
        result = self.client.session[KEY]
        self.assertEqual(result["business_id"], self.a.pk)
        self.assertIsNone(result["branch_id"])
        self.assertNotEqual(revision, result["revision"])
        self.assertEqual(self.client.post(self.select, {"business": self.b.pk}).status_code, 302)
        self.assertEqual(self.client.post(self.switch, {"branch": self.other_branch.pk}).status_code, 302)
        self.assertEqual(self.client.session[KEY]["branch_id"], self.other_branch.pk)
        self.assertEqual(self.client.session[KEY]["business_id"], self.b.pk)

    def test_revoked_business_context_returns_to_chooser(self):
        self.choose_a()
        BusinessEntityMembership.objects.filter(user=self.owner, business_entity=self.a).update(is_active=False)
        self.assertRedirects(self.client.get(self.home), self.choose, fetch_redirect_response=False)
        self.assertNotIn(KEY, self.client.session)

    def make_personnel(self):
        return BusinessEntityStaffMembership.objects.create(
            user=self.worker, business_entity=self.a, created_by=self.owner,
            employee_id="ENTRY001", restricted_login=True, lifecycle_status="active", is_active=True,
        )

    def test_branch_personnel_can_open_advertised_help_without_operational_grants(self):
        member = self.make_personnel()
        UserStoreAssignment.objects.update_or_create(user=self.worker, store=self.branch, defaults={"is_active": True})
        self.worker.store = self.branch
        self.worker.save(update_fields=["store"])
        self.client.force_login(self.worker)
        self.client.post(self.select, {"business": self.a.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.assertEqual(self.client.session[KEY]["branch_id"], self.branch.pk)
        help_url = reverse("core:help_center")
        self.assertContains(self.client.get(self.home), f'href="{help_url}"')
        page = self.client.get(help_url + "?app=store")
        self.assertContains(page, "Account and workspace")
        self.assertNotContains(page, "Receive and verify stock")
        self.assertEqual(page.context["selected_app"], "")
        self.assertEqual(self.client.get(reverse("core:modules")).status_code, 403)
        member.is_active = False
        member.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(help_url).status_code, 403)

    def test_business_only_personnel_does_not_gain_branch_operations(self):
        self.make_personnel()
        self.assertEqual(list(business_context_businesses(self.worker)), [self.a])
        self.assertFalse(businesses(self.worker).exists())
        self.assertFalse(branches(self.worker, self.a.pk).exists())
        self.client.force_login(self.worker)
        self.assertContains(self.client.get(self.home), self.a.registered_name)
        self.assertIsNone(self.client.session[KEY]["branch_id"])
        self.assertEqual(self.client.get(reverse("inventory:overview")).status_code, 403)
        self.assertEqual(self.client.post(self.switch, {"branch": self.branch.pk}).status_code, 403)
        self.assertEqual(self.client.post(self.select, {"business": self.foreign.pk}).status_code, 403)

    def test_conflicting_personnel_identity_is_denied(self):
        self.make_personnel()
        self.worker.groups.add(Group.objects.create(name="entry-conflict"))
        self.assertFalse(business_context_businesses(self.worker).exists())
        self.client.force_login(self.worker)
        self.assertEqual(self.client.get(self.home).status_code, 403)

    def test_platform_is_separate_and_default_redirect_used_after_otp(self):
        platform = User.objects.create_superuser(
            username="entry-platform", email="entry-platform@example.test", password="test-password",
        )
        self.assertIsNone(login_destination(platform))
        self.client.force_login(platform)
        self.assertEqual(self.client.get(self.home).status_code, 403)
        self.assertEqual(self.client.post(self.select, {"business": self.a.pk}).status_code, 403)
        # verify_login calls get_default_redirect_url after establishing assurance.
        from types import SimpleNamespace
        view = LoginView()
        view.request = SimpleNamespace(user=self.owner)
        self.assertEqual(view.get_default_redirect_url(), self.home)

    @override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=False)
    def test_disabled_feature_preserves_existing_workspace_switch(self):
        self.client.force_login(self.owner)
        self.assertIsNone(login_destination(self.owner))
        self.assertEqual(self.client.get(self.home).status_code, 403)
        self.assertEqual(self.client.post(self.switch, {"branch": self.branch.pk}).status_code, 302)
        self.assertEqual(self.client.session[KEY]["branch_id"], self.branch.pk)

    def test_owner_sees_previews_without_a_subscription(self):
        self.choose_a()
        response = self.client.get(self.home)
        self.assertContains(response, "My applications")
        self.assertContains(response, "School management and enrollment")
        self.assertNotContains(response, "Outside your plan")
        self.assertNotContains(response, "Review subscription")

    def test_business_only_employee_has_no_catalog(self):
        self.make_personnel()
        self.client.force_login(self.worker)
        response = self.client.get(self.home)
        self.assertContains(response, "No application shortcuts")
        self.assertNotContains(response, "School management and enrollment")
        self.assertNotContains(response, "Outside your plan")

    @override_settings(ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True)
    def test_plan_lock_tracks_selected_business_and_suspension(self):
        from django.utils import timezone
        from apps.core.models import BusinessSubscription, SubscriptionPlan
        from apps.core.registry import synchronize

        synchronize(dry_run=False)
        plan = SubscriptionPlan.objects.create(code="entry-basic", version=1)
        sub = BusinessSubscription.objects.create(business=self.a, plan=plan, starts_at=timezone.now())
        self.choose_a()
        response = self.client.get(self.home)
        self.assertContains(response, "Outside your plan")
        self.assertContains(response, "Review subscription")
        self.assertNotContains(response, reverse("catalog:product_list"))
        self.client.post(self.select, {"business": self.b.pk})
        self.assertNotContains(self.client.get(self.home), "Outside your plan")
        self.choose_a()
        plan.modules.add("aes.retail.catalog")
        sub.suspended_modules.add("aes.retail.catalog")
        response = self.client.get(self.home)
        self.assertNotContains(response, "Outside your plan")
        self.assertNotContains(response, reverse("catalog:product_list"))

    def test_business_user_tabs_follow_workspace_without_branch(self):
        self.make_personnel()
        self.choose_a()
        directory = reverse("accounts:business_user_list")
        personnel = reverse("accounts:personnel_list")
        index = reverse("stores:business_administrator_index")
        admins = reverse("stores:business_administrators", args=[self.a.pk])
        response = self.client.get(directory)
        self.assertNotContains(response, "All authorized businesses")
        self.assertEqual({row["business_entity_id"] for row in response.context["page_obj"]}, {self.a.pk})
        self.assertContains(response, admins)
        self.assertRedirects(self.client.get(index), admins)
        self.assertContains(self.client.get(personnel), self.worker.username)
        for url in (directory, personnel, index):
            self.assertEqual(self.client.get(url, {"business": self.b.pk}).status_code, 403)
        self.assertEqual(self.client.get(reverse("stores:business_administrators", args=[self.b.pk])).status_code, 404)

        self.assertRedirects(self.client.post(self.select, {"business": self.b.pk}), self.home,
                             fetch_redirect_response=False)
        response = self.client.get(directory, {"business": ""})
        self.assertEqual({row["business_entity_id"] for row in response.context["page_obj"]}, {self.b.pk})
        self.assertNotContains(self.client.get(personnel), self.worker.username)
        self.assertEqual(self.client.get(admins).status_code, 404)
        self.assertEqual(self.client.get(directory, {"business": self.a.pk}).status_code, 403)

    def test_business_labels_and_search_in_directory_and_terminals(self):
        BusinessEntity.objects.filter(pk=self.a.pk).update(business_name="Sunrise Market")
        POSTerminal.objects.create(store=self.branch, name="Counter One", code="T01")
        self.make_personnel()
        self.choose_a()
        label = "Sunrise Market (ENTRYA)"
        for term in ("Sunrise", "ENTRYA"):
            directory = self.client.get(reverse("accounts:business_user_list"), {"q": term})
            self.assertContains(directory, f'value="{label}"')
            self.assertContains(directory, f"<td>{label}</td>", count=2)
            settings = self.client.get(reverse("stores:settings"), {"tab": "terminals", "q": term})
            self.assertContains(settings, "Counter One")
            self.assertContains(settings, f'<span class="fw-semibold">{label}</span>')

    def test_business_user_tabs_require_selection(self):
        self.client.force_login(self.owner)
        for name in ("accounts:business_user_list", "accounts:personnel_list",
                     "stores:business_administrator_index"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    @override_settings(ERP_BUSINESS_WORKSPACE_ENABLED=False)
    def test_legacy_directory_retains_business_filter(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("accounts:business_user_list"))
        self.assertContains(response, "All authorized businesses")
        for entity in (self.a, self.b):
            label = f"{entity.registered_name} ({entity.code})"
            self.assertContains(response, f"<td>{label}</td>")
            self.assertContains(response, f">{label}</option>")
        self.assertEqual({row["business_entity_id"] for row in response.context["page_obj"]},
                         {self.a.pk, self.b.pk})

    def test_organization_and_settings_follow_business_switch(self):
        self.choose_a()
        for selected, other, branch, excluded in (
            (self.a, self.b, self.branch, self.other_branch),
            (self.b, self.a, self.other_branch, self.branch),
        ):
            if selected == self.b:
                self.client.post(self.select, {"business": selected.pk})
            org = self.client.get(reverse("organization:index"))
            self.assertEqual(list(org.context["page_obj"]), [selected])
            self.assertEqual(self.client.get(reverse("organization:overview", args=[other.pk])).status_code, 403)
            edit = reverse("organization:metadata_create", args=[other.pk, "units"])
            self.assertEqual(self.client.post(edit, {"name": "Wrong workspace"}).status_code, 403)
            settings = self.client.get(reverse("stores:settings"))
            self.assertEqual(list(settings.context["business_entities"]), [selected])
            self.assertEqual(list(settings.context["stores"]), [branch])
            options = self.client.get(reverse("stores:business_options"), {"mode": "store"})
            self.assertEqual([row[0] for row in options.json()["results"]], [selected.pk])
            self.assertEqual(self.client.post(reverse("stores:store_edit", args=[excluded.pk])).status_code, 404)

    def test_owner_billing_totals_and_statement_follow_selected_business(self):
        from django.utils import timezone
        from apps.core.models import BillingStatement, BusinessSubscription, SubscriptionPlan

        plan = SubscriptionPlan.objects.create(code="entry-billing", version=1)
        for business, amount in ((self.a, 100), (self.b, 200)):
            sub = BusinessSubscription.objects.create(business=business, plan=plan, starts_at=timezone.now())
            bill = BillingStatement.objects.create(
                subscription=sub, plan=plan, amount=amount, cycle=plan.cycle,
                due=timezone.localdate(), instructions="Test", previous_end=timezone.now(),
            )
        self.choose_a()
        url = reverse("core:my_subscription")
        response = self.client.get(url)
        self.assertEqual(list(response.context["businesses"]), [self.a])
        self.assertEqual(response.context["outstanding"], 100)
        statement = reverse("core:statement", args=[bill.pk])
        self.assertEqual(self.client.get(statement).status_code, 404)
        self.assertEqual(self.client.post(statement, {}).status_code, 404)
        self.client.post(self.select, {"business": self.b.pk})
        response = self.client.get(url)
        self.assertEqual(response.context["outstanding"], 200)
        self.assertEqual(list(response.context["page_obj"]), [bill])

    def test_administration_requires_workspace_before_listing(self):
        self.client.force_login(self.owner)
        for name in ("organization:index", "stores:settings", "core:my_subscription"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_store_link_cannot_supply_branch_or_unlock_missing_modules(self):
        self.choose_a()
        url = reverse("stores:store_management")
        self.assertRedirects(self.client.get(url, {"branch": self.branch.pk}), self.home,
                             fetch_redirect_response=False)
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.assertNotContains(self.client.get(self.home), "Open Store Management")
        self.assertRedirects(self.client.get(url), self.home, fetch_redirect_response=False)
        self.assertEqual(self.client.post(url).status_code, 405)
        with self.settings(ERP_BUSINESS_WORKSPACE_ENABLED=False):
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_location_codes_are_branch_local_and_workspace_scoped(self):
        from django.db import IntegrityError, transaction
        from .models import Warehouse

        self.choose_a()
        sibling = Store.objects.create(name="Sibling", code="ENTRYA2", business_entity=self.a)
        create = reverse("stores:warehouse_create")

        def data(branch, name="Stockroom", code=" main "):
            return {"business_entity": branch.business_entity_id, "store": branch.pk,
                    "code": code, "name": name, "kind": "warehouse", "is_active": "on"}

        for branch in (self.branch, sibling):
            self.assertEqual(self.client.post(create, data(branch)).status_code, 302)
        first = Warehouse.objects.get(store=self.branch, code="MAIN")
        edit = reverse("stores:warehouse_edit", args=[first.pk])
        self.assertEqual(self.client.post(edit, data(self.branch, "Updated")).status_code, 302)
        duplicate = self.client.post(create, data(self.branch, "Second"))
        self.assertIn("code", duplicate.context["form"].errors)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Warehouse.objects.create(store=self.branch, code="MAIN", name="Bypass")
        self.assertEqual(self.client.post(create, data(self.other_branch)).status_code, 200)
        self.assertFalse(Warehouse.objects.filter(store=self.other_branch).exists())
        self.client.post(self.select, {"business": self.b.pk})
        self.assertEqual(self.client.post(create, data(self.other_branch)).status_code, 302)
        self.assertEqual(Warehouse.objects.filter(code="MAIN").count(), 3)
        self.assertEqual(self.client.post(edit, data(self.branch)).status_code, 404)
        toggle = reverse("stores:warehouse_toggle", args=[first.pk])
        self.assertEqual(self.client.post(toggle).status_code, 404)

    def test_location_edit_cannot_bypass_default_deactivation_guard(self):
        from .models import Warehouse

        self.choose_a()
        location = Warehouse.objects.create(store=self.branch, code="POS", name="Floor", is_default=True)
        edit = reverse("stores:warehouse_edit", args=[location.pk])
        response = self.client.post(edit, {
            "business_entity": self.a.pk, "store": self.branch.pk,
            "code": "POS", "name": "Floor", "kind": "floor",
        })
        self.assertContains(response, "Choose another POS default location")
        self.assertTrue(response.context["form"].fields["is_active"].disabled)
        self.assertIn("is_default", response.context["form"].errors)
        location.refresh_from_db()
        self.assertTrue(location.is_default and location.is_active)


    def test_owner_switch_is_session_only_and_rejects_stale_selection(self):
        self.choose_a()
        self.client.post(self.select, {"business": self.b.pk})
        revision = self.client.session[KEY]["revision"]
        self.assertEqual(self.client.post(self.switch, {"branch": self.foreign_branch.pk}).status_code, 404)
        data = {"branch": self.other_branch.pk, "revision": revision}
        self.assertEqual(self.client.post(self.switch, data).status_code, 302)
        response = self.client.get(self.home)
        self.assertContains(response, "Operating now")
        self.assertContains(response, 'aria-current="true"')
        self.assertNotContains(response, "Set operating branch")
        self.assertEqual(self.client.post(self.switch, {"branch": "", "revision": revision}).status_code, 403)
        self.assertEqual(self.client.session[KEY]["branch_id"], self.other_branch.pk)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.store_id, self.branch.pk)
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.owner, store=self.other_branch).exists())
        Store.objects.filter(pk=self.other_branch.pk).update(is_active=False)
        self.assertFalse(branches(self.owner, self.b.pk).exists())

    def test_owner_switch_leaves_cashier_in_assigned_branch(self):
        self.make_personnel()
        self.worker.store = self.branch
        self.worker.save(update_fields=["store"])
        UserStoreAssignment.objects.update_or_create(user=self.worker, store=self.branch, defaults={"is_active": True})
        second = Store.objects.create(business_entity=self.a, name="Second", code="SEC")
        employee = Client()
        employee.force_login(self.worker)
        employee.get(self.home)
        self.assertEqual(employee.session[KEY]["branch_id"], self.branch.pk)
        self.choose_a()
        self.client.post(self.switch, {"branch": second.pk})
        self.assertEqual(self.client.session[KEY]["branch_id"], second.pk)
        self.assertEqual(employee.post(self.switch, {"branch": second.pk}).status_code, 404)
        employee.get(self.home)
        self.assertEqual(employee.session[KEY]["branch_id"], self.branch.pk)
        self.assertEqual(list(branches(self.worker, self.a.pk)), [self.branch])

    def test_administrator_cannot_self_assign_owner_branch(self):
        BusinessEntityMembership.objects.create(
            business_entity=self.b, user=self.other, role=BusinessEntityMembership.Role.ADMINISTRATOR,
            is_active=True,
        )
        self.client.force_login(self.other)
        self.client.post(self.select, {"business": self.b.pk})
        self.assertNotContains(self.client.get(self.home), "Set operating branch")
        response = self.client.post(self.switch, {
            "branch": self.other_branch.pk, "revision": self.client.session[KEY]["revision"],
        })
        self.assertEqual(response.status_code, 404)
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.other, store=self.other_branch).exists())
