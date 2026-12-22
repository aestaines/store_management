from django.test import TestCase
from unittest.mock import Mock

from apps.accounts.staff_permissions import configured_permissions


class ConfiguredPermissionTests(TestCase):
    def test_inherit_allow_deny_and_excluded_codes(self):
        member = Mock(role="Cashier")
        member.permission_overrides.values_list.return_value = [
            ("view_sales", "deny"), ("view_inventory", "allow"),
            ("manage_users", "allow"),
        ]
        result = configured_permissions(member)
        self.assertIn("use_pos", result)
        self.assertIn("view_inventory", result)
        self.assertNotIn("view_sales", result)
        self.assertNotIn("manage_users", result)

    def test_unknown_role_fails_closed(self):
        member = Mock(role="Store Owner")
        self.assertEqual(configured_permissions(member), frozenset())
        member.permission_overrides.values_list.assert_not_called()


from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from unittest.mock import patch
from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_permissions import replace_staff_overrides


class StaffOverrideServiceTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.other = U.objects.create_user(username="other", email="other@example.test")
        self.entity = create_business_entity(owner=self.owner, code="PERM", registered_name="Permissions")
        self.foreign = create_business_entity(owner=self.other, code="OTHER", registered_name="Other")
        self.member = provision_staff_account(actor=self.owner, business_entity=self.entity,
            username="worker", email="worker@example.test", role="Cashier", employee_id="E1")

    def replace(self, overrides, actor=None, entity=None):
        return replace_staff_overrides(actor=actor or self.owner,
            business_entity=entity or self.entity, membership_id=self.member.pk,
            overrides=overrides)

    def test_replace_and_reset(self):
        self.replace({"view_sales": "deny", "view_inventory": "allow"})
        self.assertNotIn("view_sales", configured_permissions(self.member))
        self.assertIn("view_inventory", configured_permissions(self.member))
        self.replace({})
        self.assertFalse(self.member.permission_overrides.exists())
        self.assertIn("view_sales", configured_permissions(self.member))

    def test_foreign_and_delegated_authority_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace({"view_sales": "deny"}, actor=self.other)
        with self.assertRaises(ValidationError):
            self.replace({"view_sales": "deny"}, actor=self.other, entity=self.foreign)
        add_business_administrator(actor=self.owner, business_entity=self.entity, user=self.other)
        with self.assertRaises(PermissionDenied):
            self.replace({"view_sales": "deny"}, actor=self.other)
        self.assertFalse(self.member.permission_overrides.exists())

    def test_invalid_override_does_not_replace(self):
        self.replace({"view_sales": "deny"})
        for overrides in ({"manage_users": "allow"}, {"view_sales": "invalid"}):
            with self.assertRaises(ValidationError):
                self.replace(overrides)
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"view_sales": "deny"})

    def test_audit_failure_rolls_back(self):
        self.replace({"view_sales": "deny"})
        with patch("apps.accounts.staff_permissions.record", side_effect=RuntimeError("audit failure")):
            with self.assertRaises(RuntimeError):
                self.replace({"view_inventory": "allow"})
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"view_sales": "deny"})


    def test_role_change_requires_reset(self):
        from apps.accounts.staff_access import change_staff_role
        self.replace({"view_sales": "deny"})
        with self.assertRaises(ValidationError):
            change_staff_role(actor=self.owner, business_entity=self.entity,
                              user=self.member.user, role="Store Manager")
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, "Cashier")
        self.replace({})
        change_staff_role(actor=self.owner, business_entity=self.entity,
                          user=self.member.user, role="Store Manager")
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, "Store Manager")

    def test_editor_scope_and_filter_retention(self):
        from django.urls import reverse
        url = reverse("accounts:personnel_permissions", args=[self.member.pk])
        query = "?q=worker&status=pending&per_page=25"
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(url + query), "Saved configuration")
        self.assertEqual(self.client.get(url + query).status_code, 200)
        self.replace({"view_sales": "deny"})
        from apps.accounts.staff_permissions import configuration_version
        version = configuration_version(self.member.role, {"view_sales": "deny"})
        response = self.client.post(url + query, {"action": "reset", "version": version})
        self.assertRedirects(response, reverse("accounts:personnel_list") + query)
        self.assertFalse(self.member.permission_overrides.exists())
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)


    def test_delegated_grants_limit_changes(self):
        from apps.accounts.business_permission_service import replace_business_permissions
        admin = add_business_administrator(actor=self.owner, business_entity=self.entity, user=self.other)
        replace_business_permissions(actor=self.owner, business_entity=self.entity,
                                     membership_id=admin.pk, codes=["staff_access.manage", "inventory.view"])
        self.replace({"use_pos": "deny"})
        self.replace({"use_pos": "deny", "view_inventory": "allow"}, actor=self.other)
        with self.assertRaises(PermissionDenied):
            self.replace({}, actor=self.other)
        with self.assertRaises(PermissionDenied):
            self.replace({"use_pos": "deny", "view_sales": "allow"}, actor=self.other)
        self.replace({"use_pos": "deny"}, actor=self.other)
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"use_pos": "deny"})


    def test_delegated_role_change_cannot_bypass_grants(self):
        from apps.accounts.business_permission_service import replace_business_permissions
        from apps.accounts.staff_access import change_staff_role
        admin = add_business_administrator(actor=self.owner, business_entity=self.entity, user=self.other)
        replace_business_permissions(actor=self.owner, business_entity=self.entity,
                                     membership_id=admin.pk, codes=["staff_access.manage", "inventory.view"])
        with self.assertRaises(PermissionDenied):
            change_staff_role(actor=self.other, business_entity=self.entity,
                              user=self.member.user, role="Store Manager")
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, "Cashier")


    def test_stale_configuration_cannot_overwrite_newer_changes(self):
        from apps.accounts.staff_permissions import configuration_version
        version = configuration_version(self.member.role, {})
        self.replace({"view_sales": "deny"})
        with self.assertRaises(ValidationError):
            replace_staff_overrides(actor=self.owner, business_entity=self.entity,
                membership_id=self.member.pk, overrides={}, expected_version=version)
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"view_sales": "deny"})

    def test_saved_template_and_individual_override_are_shown_after_save(self):
        from django.contrib.auth.models import Group, Permission
        from django.urls import reverse
        from apps.accounts.staff_permissions import ELIGIBLE_CODES

        cashier, _ = Group.objects.get_or_create(name="Cashier")
        cashier.permissions.set(Permission.objects.filter(content_type__app_label="accounts",
                                                          codename="view_products"))
        self.assertEqual(configured_permissions(self.member), {"view_products"})
        self.client.force_login(self.owner)
        url = reverse("accounts:personnel_permissions", args=[self.member.pk])
        data = {code: "inherit" for code in ELIGIBLE_CODES}
        data.update(action="save", version=self.client.get(url).context["version"],
                    view_inventory="allow", view_products="deny")
        response = self.client.post(url, data, follow=True)
        self.assertRedirects(response, url)
        self.assertEqual(configured_permissions(self.member), {"view_inventory"})
        rows = {r["code"]: r for group in response.context["groups"] for r in group["rows"]}
        self.assertTrue(rows["view_products"]["default"])
        self.assertFalse(rows["view_products"]["configured"])
        self.assertTrue(rows["view_inventory"]["configured"])
        self.assertContains(response, "Saved · Allow")
        self.assertContains(response, "Saved · Deny")

    def test_inactive_administrator_history_allows_override_edit(self):
        from apps.accounts.models import BusinessEntityMembership
        admin = BusinessEntityMembership.objects.create(
            business_entity=self.entity, user=self.member.user,
            role="administrator", is_active=False,
        )
        self.replace({"view_inventory": "allow", "view_sales": "deny"})
        self.assertEqual(dict(self.member.permission_overrides.values_list("code", "decision")),
                         {"view_inventory": "allow", "view_sales": "deny"})
        admin.is_active = True
        admin.save(update_fields=["is_active"])
        with self.assertRaises(ValidationError):
            self.replace({})
        self.assertEqual(self.member.permission_overrides.count(), 2)
