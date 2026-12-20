import json
from io import StringIO

from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityStaffMembership, PersonnelPermissionOverride, User, UserStoreAssignment
from apps.core.access_comparison import compare_access
from apps.core.functional_roles import REVIEWED, TEMPLATES, save_role, set_assignment
from apps.core.models import BusinessSubscription
from apps.core.registry import synchronize
from apps.stores.models import Store


class ComparisonTests(TestCase):
    def setUp(self):
        synchronize(dry_run=False)
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.staff = User.objects.create_user(username="staff", email="staff@example.test")
        self.biz = create_business_entity(owner=self.owner, code="A", registered_name="A")
        self.other = create_business_entity(owner=self.owner, code="B", registered_name="B")
        self.branch = Store.objects.create(business_entity=self.biz, name="A", code="A")
        self.second = Store.objects.create(business_entity=self.biz, name="A2", code="A2")
        self.foreign = Store.objects.create(business_entity=self.other, name="B", code="B")
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.biz, created_by=self.owner, user=self.staff, role="Cashier",
        )
        for branch in (self.branch, self.second, self.foreign):
            UserStoreAssignment.objects.create(user=self.staff, store=branch)
        call_command("provision_subscription", business=self.biz.pk, plan="example", revision=1,
                     module=["aes.retail.catalog", "aes.retail.sales", "aes.retail.inventory",
                             "aes.retail.pos"], apply=True, stdout=StringIO())
        self.scope = dict(business_id=self.biz.pk, member_id=self.member.pk, branch_id=self.branch.pk)

    def role(self, name="cashier"):
        return save_role(actor=self.owner, business_id=self.biz.pk, name=name, actions=TEMPLATES[name])

    def assign(self, role, active=True, **changes):
        return set_assignment(actor=self.owner, role_id=role.pk, active=active, **(self.scope | changes))

    def check_action(self, action="aes.retail.catalog.view", **changes):
        params = dict(operator_id=self.staff.pk, business_id=self.biz.pk, branch_id=self.branch.pk)
        return compare_access(action=action, **(params | changes))

    def test_branch_role_is_only_a_proposal(self):
        self.assign(self.role("stock_viewer"))
        item = self.check_action()
        self.assertTrue(item.proposed)
        self.assertFalse(item.legacy_candidate)
        self.assertEqual(self.check_action(branch_id=self.second.pk).reason, "no_effective_role")
        self.assertEqual(self.check_action(branch_id=self.foreign.pk).reason, "outside_scope")
        self.assertEqual(self.check_action(business_id=self.other.pk, branch_id=self.foreign.pk).reason,
                         "outside_scope")
        self.assertFalse(self.staff.user_permissions.exists())

    def test_revocation_and_denial(self):
        self.assign(self.role("stock_viewer"))
        PersonnelPermissionOverride.objects.create(membership=self.member, code="view_products", decision="deny")
        self.assertFalse(self.check_action().proposed)
        UserStoreAssignment.objects.filter(user=self.staff, store=self.branch).update(is_active=False)
        self.assertEqual(self.check_action().reason, "outside_scope")

    def test_setup_suspension_expiration(self):
        self.assign(self.role())
        self.assertIn("primary_branch", self.check_action("aes.retail.pos.open").missing)
        sub = BusinessSubscription.objects.get()
        sub.suspended_modules.add("aes.retail.catalog")
        self.assertEqual(self.check_action("aes.retail.pos.open").reason, "suspended")
        sub.ends_at = timezone.now()
        sub.save()
        self.assertEqual(self.check_action().reason, "outside_term")

    def test_legacy_unfiltered_with_permission(self):
        self.staff.user_permissions.add(Permission.objects.get(content_type__app_label="accounts",
                                                              codename="view_products"))
        item = self.check_action(business_id=self.other.pk, branch_id=self.foreign.pk)
        self.assertTrue(item.legacy_candidate)
        self.assertFalse(item.proposed)

    def test_platform_and_inactive_users(self):
        for field, value in [("is_superuser", True), ("is_active", False)]:
            User.objects.filter(pk=self.staff.pk).update(**({"is_superuser": False} | {field: value}))
            self.assertEqual(self.check_action().reason, "ineligible_operator")

    def test_restricted_identity_and_unknown_action(self):
        self.member.restricted_login = True
        self.member.save()
        self.assertEqual(self.check_action().reason, "invalid_identity")
        with self.assertRaises(ValueError):
            self.check_action("aes.platform.users.manage")

    def test_command(self):
        output = StringIO()
        call_command("compare_branch_access", business=self.biz.pk, branch=self.branch.pk,
                     operator=self.staff.pk, stdout=output)
        rows = json.loads(output.getvalue())
        self.assertEqual([row["action"] for row in rows], sorted(REVIEWED))
        self.assertNotIn(self.staff.email, output.getvalue())

    def test_valid_restricted_staff_remain_blocked_by_live_middleware(self):
        self.assign(self.role("stock_viewer"))
        UserStoreAssignment.objects.filter(user=self.staff, store=self.foreign).delete()
        User.objects.filter(pk=self.staff.pk).update(store=self.branch)
        self.member.restricted_login = True
        self.member.save()
        item = self.check_action()
        self.assertTrue(item.proposed)
        self.assertTrue(item.restricted_login)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse("catalog:product_list")).status_code, 403)
