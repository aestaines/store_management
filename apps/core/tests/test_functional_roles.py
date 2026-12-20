from io import StringIO
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    BusinessEntityStaffMembership, PersonnelPermissionOverride, User, UserStoreAssignment,
)
from apps.accounts.staff_access import deactivate_staff_membership
from apps.accounts.staff_branch_access import assign_staff_branch, deactivate_staff_branch
from apps.accounts.store_access import assign_user_to_store, deactivate_store_assignment
from apps.organization.models import JobPosition, PersonnelPositionAssignment
from apps.core.functional_roles import set_position_recommendations, suggested_roles
from apps.audit_logs.models import AuditLog
from apps.stores.models import Store
from apps.core.functional_roles import TEMPLATES, preview_actions, save_role, set_assignment
from apps.core.models import BranchRoleAssignment, BusinessRole, BusinessSubscription
from apps.core.registry import synchronize


class FunctionalRoleTests(TestCase):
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

    def test_multiple_roles_never_leak_or_change_global_permissions(self):
        self.assertFalse(preview_actions(**self.scope))
        self.assign(self.role())
        self.assign(self.role("stock_viewer"))
        self.assertEqual(preview_actions(**self.scope), set(TEMPLATES["cashier"] + TEMPLATES["stock_viewer"]))
        self.assertFalse(preview_actions(**(self.scope | {"branch_id": self.second.pk})))
        self.assertFalse(self.staff.groups.exists())
        self.assertFalse(self.staff.user_permissions.exists())

    def test_foreign_branch_member_and_role_rejected(self):
        role = self.role()
        with self.assertRaises(PermissionDenied):
            self.assign(role, branch_id=self.foreign.pk)
        member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.other, created_by=self.owner, user=self.staff, role="Cashier",
        )
        with self.assertRaises(PermissionDenied):
            self.assign(role, member_id=member.pk)
        foreign_role = BusinessRole.objects.create(business=self.other, name="Other", actions=list(TEMPLATES["cashier"]))
        with self.assertRaises(BusinessRole.DoesNotExist):
            self.assign(foreign_role)
        self.assertFalse(BranchRoleAssignment.objects.exists())

    def test_self_assignment_and_global_admin_denied(self):
        role = self.role()
        for actor in (self.staff, User.objects.create_superuser(
                username="root", email="root@example.test", password="test-only")):
            with self.assertRaises(PermissionDenied):
                set_assignment(actor=actor, role_id=role.pk, active=True, **self.scope)
        self.biz.memberships.update(is_active=False)
        with self.assertRaises(PermissionDenied):
            self.assign(role)

    def test_unreviewed_duplicate_and_unknown_actions_denied(self):
        for keys in ([], ["aes.platform.users.manage"], ["unknown"], TEMPLATES["cashier"] * 2):
            with self.assertRaises(ValidationError):
                save_role(actor=self.owner, business_id=self.biz.pk, name="Example", actions=keys)

    def test_customization_does_not_mutate_template(self):
        role = self.role()
        self.assign(role)
        save_role(actor=self.owner, business_id=self.biz.pk, role_id=role.pk,
                  name="Counter", actions=["aes.retail.pos.open"])
        self.assertEqual(preview_actions(**self.scope), {"aes.retail.pos.open"})
        self.assertEqual(len(TEMPLATES["cashier"]), 3)

    def test_denial_wins_over_role_and_allow_never_grants(self):
        self.assign(self.role("stock_viewer"))
        PersonnelPermissionOverride.objects.create(membership=self.member, code="inventory.view", decision="deny")
        PersonnelPermissionOverride.objects.create(membership=self.member, code="sales.view", decision="allow")
        self.assertEqual(preview_actions(**self.scope), {"aes.retail.catalog.view"})

    def test_revocation_works_after_branch_access_removed(self):
        role = self.role()
        self.assign(role)
        self.assign(role)
        self.assertEqual(BranchRoleAssignment.objects.count(), 1)
        UserStoreAssignment.objects.filter(user=self.staff).update(is_active=False)
        self.assertFalse(preview_actions(**self.scope))
        self.assign(role, False)
        self.assign(role, False)
        self.assertFalse(BranchRoleAssignment.objects.get().is_active)
        self.assertEqual(AuditLog.objects.filter(message="Branch role assignment changed.").count(), 2)

    def test_suspension_and_inactive_member(self):
        role = self.role()
        self.assign(role)
        BusinessSubscription.objects.get().suspended_modules.add("aes.retail.catalog")
        self.assertFalse(preview_actions(**self.scope))
        with self.assertRaises(ValidationError):
            self.assign(role)
        BusinessSubscription.objects.get().suspended_modules.clear()
        self.member.lifecycle_status = "pending"
        self.member.save()
        self.assertFalse(preview_actions(**self.scope))
        with self.assertRaises(PermissionDenied):
            self.assign(role)

    def test_audit_failure_rolls_back(self):
        role = self.role()
        with patch("apps.core.functional_roles.record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.assign(role)
        self.assertFalse(BranchRoleAssignment.objects.exists())

    def position(self, business=None, code="POS"):
        return JobPosition.objects.create(business_entity=business or self.biz, code=code, title=code)

    def recommend(self, position, roles):
        return set_position_recommendations(
            actor=self.owner, business_id=self.biz.pk, position_id=position.pk,
            role_ids=[role.pk for role in roles],
        )

    def test_personnel_review_shows_position_recommendations_without_grants(self):
        position, role = self.position(), self.role()
        self.recommend(position, [role])
        PersonnelPositionAssignment.objects.create(membership=self.member, position=position)
        self.staff.store = self.branch
        self.staff.save(update_fields=["store"])
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:personnel_permissions", args=[self.member.pk]))
        self.assertEqual(page.context["suggestions"], (role,))
        self.assertContains(page, "Suggested roles for the primary branch")
        listing = self.client.get(reverse("accounts:personnel_list"), {"position": position.pk})
        self.assertEqual(listing.context["page_obj"][0].position_title, position.title)
        self.assertFalse(BranchRoleAssignment.objects.exists())

    def test_title_suggestions_never_grant_or_revoke_roles(self):
        position, role, extra = self.position(), self.role(), self.role("stock_viewer")
        self.recommend(position, [role, extra])
        self.recommend(position, [extra, role])
        self.assertEqual(AuditLog.objects.filter(message="Job position role recommendations updated.").count(), 1)
        self.assertFalse(suggested_roles(actor=self.owner, **self.scope))
        link = PersonnelPositionAssignment.objects.create(membership=self.member, position=position)
        self.assertCountEqual(suggested_roles(actor=self.owner, **self.scope), [role, extra])
        self.assertFalse(preview_actions(**self.scope))
        self.assign(role)
        self.assertEqual(suggested_roles(actor=self.owner, **self.scope), (extra,))
        link.ended_at = timezone.now()
        link.save()
        PersonnelPositionAssignment.objects.create(membership=self.member, position=self.position(code="NEW"))
        self.assertFalse(suggested_roles(actor=self.owner, **self.scope))
        self.recommend(position, [])
        self.assertEqual(preview_actions(**self.scope), set(TEMPLATES["cashier"]))

    def test_recommendations_require_owner_and_matching_business(self):
        position, role = self.position(), self.role()
        self.recommend(position, [role])
        foreign = BusinessRole.objects.create(business=self.other, name="Other", actions=role.actions)
        for invalid in ([foreign], [role, role]):
            with self.assertRaises(ValidationError):
                self.recommend(position, invalid)
        with self.assertRaises(PermissionDenied):
            self.recommend(self.position(self.other), [role])
        with self.assertRaises(PermissionDenied):
            set_position_recommendations(actor=self.staff, business_id=self.biz.pk,
                                         position_id=position.pk, role_ids=[])
        with self.assertRaises(PermissionDenied):
            suggested_roles(actor=self.staff, **self.scope)
        self.assertEqual(list(position.recommended_roles.all()), [role])

    def test_suggestions_recheck_entitlement_and_branch(self):
        position, role = self.position(), self.role()
        self.recommend(position, [role])
        PersonnelPositionAssignment.objects.create(membership=self.member, position=position)
        self.assertFalse(suggested_roles(actor=self.owner, **(self.scope | {"branch_id": self.foreign.pk})))
        BusinessSubscription.objects.get().suspended_modules.add("aes.retail.pos")
        self.assertFalse(suggested_roles(actor=self.owner, **self.scope))
        self.assertFalse(BranchRoleAssignment.objects.exists())

    def test_branch_reactivation_requires_new_role_decision(self):
        role = self.role()
        self.assign(role)
        self.assign(role, branch_id=self.second.pk)
        params = dict(actor=self.owner, business_entity=self.biz, user=self.staff, store=self.branch)
        deactivate_staff_branch(**params)
        assign_staff_branch(**params)
        self.assertFalse(preview_actions(**self.scope))
        self.assertTrue(preview_actions(**(self.scope | {"branch_id": self.second.pk})))
        self.assign(role)
        self.assertTrue(preview_actions(**self.scope))

    def test_legacy_branch_service_also_revokes(self):
        self.assign(self.role())
        deactivate_store_assignment(self.staff, self.branch)
        assign_user_to_store(self.staff, self.branch)
        self.assertFalse(preview_actions(**self.scope))

    def test_membership_removal_revokes_across_all_its_branches(self):
        role = self.role()
        self.assign(role)
        self.assign(role, branch_id=self.second.pk)
        deactivate_staff_membership(actor=self.owner, business_entity=self.biz, user=self.staff)
        self.assertEqual(BranchRoleAssignment.objects.filter(member=self.member, is_active=False).count(), 2)
        self.assertEqual(AuditLog.objects.filter(
            message="Functional role revoked on personnel or branch removal.").count(), 2)

    def test_failed_revocation_audit_rolls_back_branch_removal(self):
        self.assign(self.role())
        with patch("apps.core.functional_roles.record", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                deactivate_staff_branch(actor=self.owner, business_entity=self.biz,
                                        user=self.staff, store=self.branch)
        self.assertTrue(preview_actions(**self.scope))
