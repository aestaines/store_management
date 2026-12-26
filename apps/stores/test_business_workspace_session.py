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


    def test_staff_account_revokes_workspace(self):
        self.select_a()
        User.objects.filter(pk=self.owner.pk).update(is_staff=True)
        self.assertIsNone(current_workspace(self.owner, self.session))
        self.assertNotIn(KEY, self.session)

    def test_malformed_session_context_is_removed(self):
        for value in (None, True, [], "invalid"):
            with self.subTest(value=value):
                self.session[KEY] = value
                self.assertIsNone(
                    current_workspace(self.owner, self.session)
                )
                self.assertNotIn(KEY, self.session)

    def test_invalid_session_identity_is_removed(self):
        self.select_a()
        self.session[KEY]["user_id"] = True
        self.assertIsNone(current_workspace(self.owner, self.session))
        self.assertNotIn(KEY, self.session)

    def operational_request(self):
        from types import SimpleNamespace
        return SimpleNamespace(
            user=self.owner,
            session=self.session,
        )

    def test_operational_workspace_requires_revision(self):
        from apps.core.operational_workspace import (
            require_operational_workspace,
        )
        workspace = self.select_a()
        request = self.operational_request()

        for revision in (None, "", True, "incorrect"):
            with self.subTest(revision=revision):
                with self.assertRaises(PermissionDenied):
                    require_operational_workspace(
                        request, revision=revision,
                    )

        self.assertEqual(
            require_operational_workspace(
                request, revision=workspace.revision,
            ),
            workspace,
        )

    def test_operational_workspace_never_falls_back(self):
        from apps.core.operational_workspace import (
            require_operational_workspace,
        )
        self.owner.store = self.branch
        self.owner.save(update_fields=["store"])

        with self.assertRaises(PermissionDenied):
            require_operational_workspace(
                self.operational_request(),
                revision="missing",
            )

    def test_operational_workspace_requires_branch(self):
        from apps.core.operational_workspace import (
            require_operational_workspace,
        )
        workspace = select_workspace(
            self.owner, self.session, business_id=self.a.pk,
        )
        with self.assertRaises(PermissionDenied):
            require_operational_workspace(
                self.operational_request(),
                revision=workspace.revision,
            )

    def test_operational_workspace_rejects_stale_revision(self):
        from apps.core.operational_workspace import (
            require_operational_workspace,
        )
        previous = self.select_a()
        current = self.select_a()

        with self.assertRaises(PermissionDenied):
            require_operational_workspace(
                self.operational_request(),
                revision=previous.revision,
            )

        self.assertEqual(
            require_operational_workspace(
                self.operational_request(),
                revision=current.revision,
            ),
            current,
        )

    def test_business_scope_rejects_other_owned_business(self):
        from apps.core.operational_workspace import (
            require_business_scope,
        )
        workspace = self.select_a()

        require_business_scope(
            workspace, business_id=self.a.pk,
        )

        for business_id in (
            self.b.pk, self.foreign.pk, True, "1", None,
        ):
            with self.subTest(business_id=business_id):
                with self.assertRaises(PermissionDenied):
                    require_business_scope(
                        workspace, business_id=business_id,
                    )

    def test_branch_scope_rejects_other_assigned_branch(self):
        from apps.core.operational_workspace import (
            require_branch_scope,
        )
        second = Store.objects.create(
            name="Second Branch",
            code="SA2",
            business_entity=self.a,
        )
        UserStoreAssignment.objects.create(
            user=self.owner, store=second, is_active=True,
        )
        workspace = self.select_a()

        require_branch_scope(
            workspace,
            business_id=self.a.pk,
            branch_id=self.branch.pk,
        )

        with self.assertRaises(PermissionDenied):
            require_branch_scope(
                workspace,
                business_id=self.a.pk,
                branch_id=second.pk,
            )

    def test_workspace_warehouse_scope(self):
        from apps.stores.models import Warehouse
        from apps.core.operational_workspace import (
            require_workspace_warehouse,
        )

        second = Store.objects.create(
            name="Second Branch",
            code="SA2",
            business_entity=self.a,
        )

        allowed = Warehouse.objects.create(
            store=self.branch,
            code="SA1-WH",
            name="Allowed Warehouse",
            is_active=True,
        )
        outside = Warehouse.objects.create(
            store=second,
            code="SA2-WH",
            name="Outside Warehouse",
            is_active=True,
        )

        workspace = self.select_a()

        self.assertEqual(
            require_workspace_warehouse(
                workspace, warehouse_id=allowed.pk,
            ),
            allowed,
        )

        for warehouse_id in (outside.pk, True, None, -1):
            with self.subTest(warehouse_id=warehouse_id):
                with self.assertRaises(PermissionDenied):
                    require_workspace_warehouse(
                        workspace, warehouse_id=warehouse_id,
                    )

        allowed.is_active = False
        allowed.save(update_fields=["is_active"])

        with self.assertRaises(PermissionDenied):
            require_workspace_warehouse(
                workspace, warehouse_id=allowed.pk,
            )
