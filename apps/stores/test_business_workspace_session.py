from django.core.exceptions import PermissionDenied
from django.test import TestCase

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User, UserStoreAssignment
from .models import Store
from .business_workspace_session import (
    KEY, current_workspace, require_workspace, select_workspace,
)


class WorkspaceSessionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="session-owner", email="session-owner@example.test")
        self.other = User.objects.create_user(username="session-other", email="session-other@example.test")
        self.a = create_business_entity(owner=self.owner, code="SA", registered_name="Session A")
        self.b = create_business_entity(owner=self.owner, code="SB", registered_name="Session B")
        self.foreign = create_business_entity(owner=self.other, code="SF", registered_name="Session Foreign")
        self.branch = Store.objects.create(name="Main", code="SA1", business_entity=self.a)
        self.assignment, _ = UserStoreAssignment.objects.update_or_create(
            user=self.owner, store=self.branch, defaults={"is_active": True})
        self.session = {}

    def select_a(self):
        return select_workspace(self.owner, self.session, business_id=self.a.pk, branch_id=self.branch.pk)

    def test_valid_selection_and_primary_assignment_unchanged(self):
        primary = self.owner.store_id
        workspace = self.select_a()
        self.assertEqual(current_workspace(self.owner, self.session), workspace)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.store_id, primary)

    def test_foreign_business_and_cross_business_branch_rejected(self):
        original = self.select_a()
        for business_id, branch_id in ((self.foreign.pk, None), (self.b.pk, self.branch.pk)):
            with self.assertRaises(PermissionDenied):
                select_workspace(self.owner, self.session, business_id=business_id, branch_id=branch_id)
        self.assertEqual(current_workspace(self.owner, self.session), original)

    def test_switch_rejects_old_revision_and_requires_branch(self):
        old = self.select_a()
        new = select_workspace(self.owner, self.session, business_id=self.b.pk)
        self.assertNotEqual(old.revision, new.revision)
        with self.assertRaises(PermissionDenied):
            require_workspace(self.owner, self.session, revision=old.revision, require_branch=False)
        with self.assertRaises(PermissionDenied):
            require_workspace(self.owner, self.session, revision=new.revision)
        self.assertEqual(require_workspace(self.owner, self.session, revision=new.revision,
                                           require_branch=False), new)

    def test_branch_revocation_clears_context(self):
        self.select_a()
        self.assignment.is_active = False
        self.assignment.save(update_fields=["is_active"])
        self.assertIsNone(current_workspace(self.owner, self.session))
        self.assertNotIn(KEY, self.session)

    def test_inactive_business_clears_context(self):
        self.select_a()
        self.a.is_active = False
        self.a.save(update_fields=["is_active"])
        self.assertIsNone(current_workspace(self.owner, self.session))
        self.assertNotIn(KEY, self.session)

    def test_identity_change_clears_context(self):
        self.select_a()
        self.assertIsNone(current_workspace(self.other, self.session))
        self.assertNotIn(KEY, self.session)

    def test_invalid_identifiers_and_malformed_context(self):
        for value in (True, "1", -1, 2**63):
            with self.assertRaises(PermissionDenied):
                select_workspace(self.owner, self.session, business_id=value)
        self.session[KEY] = {"user_id": self.owner.pk}
        self.assertIsNone(current_workspace(self.owner, self.session))
        self.assertNotIn(KEY, self.session)
