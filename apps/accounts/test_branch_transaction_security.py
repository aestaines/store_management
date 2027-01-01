from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    BusinessEntityStaffMembership,
    UserStoreAssignment,
)
from apps.accounts.staff_branch_access import (
    assign_staff_branch,
    set_staff_primary_branch,
    deactivate_staff_branch,
)
from apps.audit_logs.models import AuditLog
from apps.core.transaction_security import (
    coordinated_business_transaction,
)
from apps.stores.models import Store


@skipUnlessDBFeature("has_select_for_update")
class BranchTransactionSecurityTests(TransactionTestCase):

    def setUp(self):
        User = get_user_model()

        self.owner = User.objects.create_user(
            username="branch-owner",
            email="branch-owner@example.test",
        )
        self.other_owner = User.objects.create_user(
            username="foreign-owner",
            email="foreign-owner@example.test",
        )
        self.worker = User.objects.create_user(
            username="branch-worker",
            email="branch-worker@example.test",
            password="Strong-example!42",
        )

        self.business = create_business_entity(
            owner=self.owner,
            code="BRSEC",
            registered_name="Branch Security Business",
        )
        self.foreign_business = create_business_entity(
            owner=self.other_owner,
            code="BRFOR",
            registered_name="Foreign Business",
        )

        self.branch = Store.objects.create(
            business_entity=self.business,
            code="BRSEC-1",
            name="Main Branch",
        )
        self.second = Store.objects.create(
            business_entity=self.business,
            code="BRSEC-2",
            name="Second Branch",
        )
        self.foreign = Store.objects.create(
            business_entity=self.foreign_business,
            code="BRFOR-1",
            name="Foreign Branch",
        )

        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business,
            user=self.worker,
            created_by=self.owner,
            role="Cashier",
            employee_id="BR-001",
            restricted_login=True,
            lifecycle_status="active",
            is_active=True,
        )

    def arguments(self, branch):
        return {
            "actor": self.owner,
            "business_entity": self.business,
            "user": self.worker,
            "store": branch,
        }

    def assign(self, branch, **kwargs):
        return assign_staff_branch(
            **self.arguments(branch), **kwargs
        )

    def test_first_assignment_becomes_primary(self):
        assignment = self.assign(self.branch)

        self.worker.refresh_from_db()
        self.assertTrue(assignment.is_active)
        self.assertEqual(self.worker.store_id, self.branch.pk)

    def test_additional_assignment_preserves_primary(self):
        self.assign(self.branch)
        self.assign(self.second)

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.store_id, self.branch.pk)
        self.assertEqual(
            UserStoreAssignment.objects.filter(
                user=self.worker, is_active=True
            ).count(),
            2,
        )

    def test_primary_branch_can_be_changed(self):
        self.assign(self.branch)
        self.assign(self.second)

        set_staff_primary_branch(
            **self.arguments(self.second)
        )

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.store_id, self.second.pk)

    def test_removing_primary_promotes_eligible_branch(self):
        self.assign(self.branch)
        self.assign(self.second)

        deactivate_staff_branch(
            **self.arguments(self.branch)
        )

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.store_id, self.second.pk)
        self.assertFalse(
            UserStoreAssignment.objects.get(
                user=self.worker, store=self.branch
            ).is_active
        )

    def test_removing_last_branch_clears_primary(self):
        self.assign(self.branch)

        deactivate_staff_branch(
            **self.arguments(self.branch)
        )

        self.worker.refresh_from_db()
        self.assertIsNone(self.worker.store_id)

    def test_foreign_branch_assignment_denied(self):
        with self.assertRaises(PermissionDenied):
            self.assign(self.foreign)

        self.assertFalse(
            UserStoreAssignment.objects.filter(
                user=self.worker
            ).exists()
        )

    def test_foreign_owner_cannot_assign_branch(self):
        args = self.arguments(self.branch)
        args["actor"] = self.other_owner

        with self.assertRaises(PermissionDenied):
            assign_staff_branch(**args)

        self.assertFalse(
            UserStoreAssignment.objects.filter(
                user=self.worker
            ).exists()
        )

    def test_assignment_works_inside_coordinated_transaction(self):
        with coordinated_business_transaction(self.business.pk):
            self.assign(self.branch)

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.store_id, self.branch.pk)

    def test_assignment_and_audit_rollback_together(self):
        before = AuditLog.objects.count()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(self.business.pk):
                self.assign(self.branch)
                raise RuntimeError("Simulated operation failure")

        self.worker.refresh_from_db()

        self.assertIsNone(self.worker.store_id)
        self.assertFalse(
            UserStoreAssignment.objects.filter(
                user=self.worker
            ).exists()
        )
        self.assertEqual(AuditLog.objects.count(), before)

    def test_primary_change_rolls_back(self):
        self.assign(self.branch)
        self.assign(self.second)

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(self.business.pk):
                set_staff_primary_branch(
                    **self.arguments(self.second)
                )
                raise RuntimeError("Simulated operation failure")

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.store_id, self.branch.pk)

    def test_branch_revocation_rolls_back(self):
        self.assign(self.branch)

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(self.business.pk):
                deactivate_staff_branch(
                    **self.arguments(self.branch)
                )
                raise RuntimeError("Simulated operation failure")

        self.worker.refresh_from_db()
        self.assertEqual(self.worker.store_id, self.branch.pk)
        self.assertTrue(
            UserStoreAssignment.objects.get(
                user=self.worker, store=self.branch
            ).is_active
        )

    def assert_branch_writer_waits(self, operation):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from django.db import close_old_connections, connections

        attempting_lock = Event()
        acquired_lock = Event()
        completed = Event()

        business_table = (
            self.business._meta.db_table.upper()
        )

        def observe_lock(execute, sql, params, many, context):
            normalized = sql.upper()

            if (
                business_table in normalized
                and "FOR UPDATE" in normalized
            ):
                attempting_lock.set()
                result = execute(sql, params, many, context)
                acquired_lock.set()
                return result

            return execute(sql, params, many, context)

        def worker():
            close_old_connections()

            try:
                with connections["default"].execute_wrapper(
                    observe_lock
                ):
                    operation()

                completed.set()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with coordinated_business_transaction(
                self.business.pk
            ):
                future = executor.submit(worker)

                self.assertTrue(
                    attempting_lock.wait(timeout=10),
                    "Writer did not reach the business lock.",
                )

                self.assertFalse(
                    acquired_lock.wait(timeout=0.5),
                    "Writer acquired an already-held business lock.",
                )

                self.assertFalse(completed.is_set())

            future.result(timeout=15)

        self.assertTrue(acquired_lock.is_set())
        self.assertTrue(completed.is_set())

    def test_concurrent_branch_assignment_waits(self):
        self.assert_branch_writer_waits(
            lambda: self.assign(self.branch)
        )

        self.worker.refresh_from_db()

        self.assertEqual(
            self.worker.store_id,
            self.branch.pk,
        )

    def test_concurrent_primary_change_waits(self):
        self.assign(self.branch)
        self.assign(self.second)

        self.assert_branch_writer_waits(
            lambda: set_staff_primary_branch(
                **self.arguments(self.second)
            )
        )

        self.worker.refresh_from_db()

        self.assertEqual(
            self.worker.store_id,
            self.second.pk,
        )

    def test_concurrent_branch_revocation_waits(self):
        self.assign(self.branch)

        self.assert_branch_writer_waits(
            lambda: deactivate_staff_branch(
                **self.arguments(self.branch)
            )
        )

        self.worker.refresh_from_db()

        self.assertIsNone(self.worker.store_id)

        self.assertFalse(
            UserStoreAssignment.objects.get(
                user=self.worker,
                store=self.branch,
            ).is_active
        )

    def test_revoked_branch_denied_in_next_transaction(self):
        from apps.accounts.store_access import can_access_store

        self.assign(self.branch)

        self.assertTrue(
            can_access_store(self.worker, self.branch)
        )

        deactivate_staff_branch(
            **self.arguments(self.branch)
        )

        with coordinated_business_transaction(
            self.business.pk
        ):
            self.worker.refresh_from_db()

            self.assertFalse(
                can_access_store(self.worker, self.branch)
            )

    def test_primary_change_visible_in_next_transaction(self):
        from apps.accounts.store_access import primary_store

        self.assign(self.branch)
        self.assign(self.second)

        set_staff_primary_branch(
            **self.arguments(self.second)
        )

        with coordinated_business_transaction(
            self.business.pk
        ):
            self.worker.refresh_from_db()

            self.assertEqual(
                primary_store(self.worker).pk,
                self.second.pk,
            )

    def test_revocation_preserves_other_branch_access(self):
        from apps.accounts.store_access import can_access_store

        self.assign(self.branch)
        self.assign(self.second)

        deactivate_staff_branch(
            **self.arguments(self.branch)
        )

        with coordinated_business_transaction(
            self.business.pk
        ):
            self.worker.refresh_from_db()

            self.assertFalse(
                can_access_store(self.worker, self.branch)
            )

            self.assertTrue(
                can_access_store(self.worker, self.second)
            )

    def deactivate_personnel_account(self):
        from apps.accounts.personnel_lifecycle import (
            deactivate_personnel,
        )

        deactivate_personnel(
            actor=self.owner,
            membership=self.member,
        )

    def reopen_personnel_account(self):
        from apps.accounts.personnel_lifecycle import (
            reopen_personnel,
        )

        reopen_personnel(
            actor=self.owner,
            membership=self.member,
        )

    def test_personnel_deactivation_waits_for_business_lock(self):
        self.assign(self.branch)

        self.assert_branch_writer_waits(
            self.deactivate_personnel_account
        )

        self.member.refresh_from_db()
        self.worker.refresh_from_db()

        self.assertFalse(self.member.is_active)
        self.assertFalse(self.worker.is_active)
        self.assertFalse(self.worker.has_usable_password())
        self.assertIsNone(self.worker.store_id)

    def test_personnel_reopening_waits_for_business_lock(self):
        self.assign(self.branch)
        self.deactivate_personnel_account()

        self.assert_branch_writer_waits(
            self.reopen_personnel_account
        )

        self.member.refresh_from_db()
        self.worker.refresh_from_db()

        self.assertEqual(
            self.member.lifecycle_status, "pending"
        )
        self.assertFalse(self.member.is_active)
        self.assertFalse(self.worker.is_active)
        self.assertFalse(self.worker.has_usable_password())

    def test_deactivation_revokes_all_branch_assignments(self):
        self.assign(self.branch)
        self.assign(self.second)

        self.deactivate_personnel_account()

        self.assertFalse(
            UserStoreAssignment.objects.filter(
                user=self.worker,
                is_active=True,
            ).exists()
        )

    def test_personnel_deactivation_rolls_back(self):
        self.assign(self.branch)
        before = AuditLog.objects.count()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(
                self.business.pk
            ):
                self.deactivate_personnel_account()
                raise RuntimeError("Simulated failure")

        self.member.refresh_from_db()
        self.worker.refresh_from_db()

        self.assertTrue(self.member.is_active)
        self.assertTrue(self.worker.is_active)
        self.assertTrue(self.worker.has_usable_password())
        self.assertEqual(
            self.worker.store_id, self.branch.pk
        )
        self.assertEqual(AuditLog.objects.count(), before)

    def test_personnel_reopening_rolls_back(self):
        self.assign(self.branch)
        self.deactivate_personnel_account()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(
                self.business.pk
            ):
                self.reopen_personnel_account()
                raise RuntimeError("Simulated failure")

        self.member.refresh_from_db()

        self.assertEqual(
            self.member.lifecycle_status, "inactive"
        )

    def test_reopened_personnel_has_no_active_branches(self):
        self.assign(self.branch)
        self.deactivate_personnel_account()
        self.reopen_personnel_account()

        self.worker.refresh_from_db()

        self.assertIsNone(self.worker.store_id)
        self.assertFalse(
            UserStoreAssignment.objects.filter(
                user=self.worker,
                is_active=True,
            ).exists()
        )

    def create_granular_overrides(self):
        from apps.core.models import (
            RegisteredModule,
            RegisteredPage,
            ModuleResource,
            CapabilityAction,
            ResourceCapability,
        )
        from apps.organization.models import (
            PersonnelPageOverride,
            PersonnelCapabilityOverride,
        )

        module, _ = RegisteredModule.objects.get_or_create(
            key="aes.retail.inventory",
            defaults={
                "definition": {},
                "available": True,
                "enabled": True,
            },
        )

        page, _ = RegisteredPage.objects.get_or_create(
            key="inventory.overview",
            defaults={
                "module": module,
                "label": "Stock Overview",
                "is_active": True,
            },
        )

        resource, _ = ModuleResource.objects.get_or_create(
            module=module,
            code="stock",
            defaults={"name": "Stock"},
        )

        action, _ = CapabilityAction.objects.get_or_create(
            code="view",
            defaults={"name": "View"},
        )

        capability, _ = ResourceCapability.objects.get_or_create(
            resource=resource,
            action=action,
        )

        PersonnelPageOverride.objects.create(
            membership=self.member,
            page=page,
            decision="allow",
        )

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=capability,
            decision="deny",
        )

    def test_deactivation_revokes_granular_overrides(self):
        self.assign(self.branch)
        self.create_granular_overrides()

        self.deactivate_personnel_account()

        self.assertFalse(
            self.member.page_overrides.exists()
        )
        self.assertFalse(
            self.member.capability_overrides.exists()
        )

    def test_reopening_clears_historical_granular_overrides(self):
        self.assign(self.branch)
        self.deactivate_personnel_account()

        # Simulate an inactive account created before
        # granular permission cleanup was introduced.
        self.create_granular_overrides()

        self.reopen_personnel_account()

        self.assertFalse(
            self.member.page_overrides.exists()
        )
        self.assertFalse(
            self.member.capability_overrides.exists()
        )

    def test_granular_revocation_rolls_back(self):
        self.assign(self.branch)
        self.create_granular_overrides()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(
                self.business.pk
            ):
                self.deactivate_personnel_account()
                raise RuntimeError("Simulated failure")

        self.assertEqual(
            self.member.page_overrides.count(), 1
        )
        self.assertEqual(
            self.member.capability_overrides.count(), 1
        )

        self.member.refresh_from_db()
        self.assertTrue(self.member.is_active)

    def test_granular_revocation_is_audited(self):
        self.assign(self.branch)
        self.create_granular_overrides()

        self.deactivate_personnel_account()

        self.assertTrue(
            AuditLog.objects.filter(
                message="Individual granular permissions revoked.",
                record_id=str(self.member.pk),
            ).exists()
        )

    def create_tracked_personnel_session(self):
        from django.contrib.sessions.backends.db import (
            SessionStore,
        )
        from apps.accounts.models import UserSession

        session = SessionStore()
        session["_auth_user_id"] = str(self.worker.pk)
        session.create()

        UserSession.objects.create(
            user=self.worker,
            session_key=session.session_key,
        )

        return session.session_key

    def test_deactivation_revokes_tracked_session(self):
        from django.contrib.sessions.models import Session
        from apps.accounts.models import UserSession

        self.assign(self.branch)
        key = self.create_tracked_personnel_session()

        self.deactivate_personnel_account()

        self.assertFalse(
            Session.objects.filter(session_key=key).exists()
        )
        self.assertFalse(
            UserSession.objects.filter(session_key=key).exists()
        )

    def test_session_revocation_rolls_back(self):
        from django.contrib.sessions.models import Session
        from apps.accounts.models import UserSession

        self.assign(self.branch)
        key = self.create_tracked_personnel_session()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(
                self.business.pk
            ):
                self.deactivate_personnel_account()
                raise RuntimeError("Simulated failure")

        self.assertTrue(
            Session.objects.filter(session_key=key).exists()
        )
        self.assertTrue(
            UserSession.objects.filter(session_key=key).exists()
        )

    def create_shared_granted_position(self):
        from apps.organization.models import (
            JobPosition,
            JobPositionPageAccess,
            JobPositionCapability,
        )

        self.create_granular_overrides()

        position = JobPosition.objects.create(
            business_entity=self.business,
            code="security-cashier",
            title="Security Cashier",
        )

        page = self.member.page_overrides.get().page
        capability = self.member.capability_overrides.get().capability

        JobPositionPageAccess.objects.create(
            position=position,
            page=page,
            is_allowed=True,
        )

        JobPositionCapability.objects.create(
            position=position,
            capability=capability,
            is_active=True,
        )

        return position

    def test_deactivation_preserves_shared_position_grants(self):
        from apps.organization.services import assign_position
        from apps.organization.models import PersonnelPositionAssignment

        self.assign(self.branch)
        position = self.create_shared_granted_position()

        second_worker = get_user_model().objects.create_user(
            username="shared-position-worker",
            email="shared-position@example.test",
            password="Strong-example!42",
        )

        second_member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business,
            user=second_worker,
            created_by=self.owner,
            role="Cashier",
            employee_id="BR-002",
            restricted_login=True,
            lifecycle_status="active",
            is_active=True,
        )

        for member in (self.member, second_member):
            assign_position(
                actor=self.owner,
                business_entity=self.business,
                membership_id=member.pk,
                position_id=position.pk,
            )

        self.deactivate_personnel_account()

        self.assertTrue(
            position.page_grants.filter(is_allowed=True).exists()
        )
        self.assertTrue(
            position.capability_grants.filter(is_active=True).exists()
        )
        self.assertFalse(
            PersonnelPositionAssignment.objects.filter(
                membership=self.member,
                ended_at__isnull=True,
            ).exists()
        )
        self.assertTrue(
            PersonnelPositionAssignment.objects.filter(
                membership=second_member,
                position=position,
                ended_at__isnull=True,
            ).exists()
        )

    def test_position_assignment_waits_for_business_lock(self):
        from apps.organization.services import assign_position
        from apps.organization.models import PersonnelPositionAssignment

        self.assign(self.branch)
        position = self.create_shared_granted_position()

        self.assert_branch_writer_waits(
            lambda: assign_position(
                actor=self.owner,
                business_entity=self.business,
                membership_id=self.member.pk,
                position_id=position.pk,
            )
        )

        self.assertTrue(
            PersonnelPositionAssignment.objects.filter(
                membership=self.member,
                position=position,
                ended_at__isnull=True,
            ).exists()
        )

    def test_position_assignment_rolls_back(self):
        from apps.organization.services import assign_position
        from apps.organization.models import PersonnelPositionAssignment

        self.assign(self.branch)
        position = self.create_shared_granted_position()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(self.business.pk):
                assign_position(
                    actor=self.owner,
                    business_entity=self.business,
                    membership_id=self.member.pk,
                    position_id=position.pk,
                )
                raise RuntimeError("Simulated assignment failure")

        self.assertFalse(
            PersonnelPositionAssignment.objects.filter(
                membership=self.member,
                ended_at__isnull=True,
            ).exists()
        )

        self.assertTrue(
            position.page_grants.filter(is_allowed=True).exists()
        )
        self.assertTrue(
            position.capability_grants.filter(is_active=True).exists()
        )

    def test_foreign_owner_cannot_assign_granted_position(self):
        from apps.organization.services import assign_position
        from apps.organization.models import PersonnelPositionAssignment

        self.assign(self.branch)
        position = self.create_shared_granted_position()

        with self.assertRaises(PermissionDenied):
            assign_position(
                actor=self.other_owner,
                business_entity=self.business,
                membership_id=self.member.pk,
                position_id=position.pk,
            )

        self.assertFalse(
            PersonnelPositionAssignment.objects.filter(
                membership=self.member,
                ended_at__isnull=True,
            ).exists()
        )

    def create_delegated_security_admin(self):
        from apps.accounts.business_access import add_business_administrator
        from apps.accounts.business_permission_service import (
            replace_business_permissions,
        )

        admin = get_user_model().objects.create_user(
            username="delegated-security-admin",
            email="delegated-security@example.test",
        )

        membership = add_business_administrator(
            actor=self.owner,
            business_entity=self.business,
            user=admin,
        )

        replace_business_permissions(
            actor=self.owner,
            business_entity=self.business,
            membership_id=membership.pk,
            codes=["personnel.manage", "staff_access.manage"],
        )

        return admin

    def test_delegated_admin_cannot_assign_granted_position(self):
        from apps.organization.services import assign_position
        from apps.organization.models import PersonnelPositionAssignment

        self.assign(self.branch)
        admin = self.create_delegated_security_admin()
        position = self.create_shared_granted_position()

        with self.assertRaisesMessage(
            PermissionDenied,
            "Only the business owner may assign positions",
        ):
            assign_position(
                actor=admin,
                business_entity=self.business,
                membership_id=self.member.pk,
                position_id=position.pk,
            )

        self.assertFalse(
            PersonnelPositionAssignment.objects.filter(
                membership=self.member,
                ended_at__isnull=True,
            ).exists()
        )

    def test_delegated_admin_can_assign_ordinary_position(self):
        from apps.organization.services import assign_position
        from apps.organization.models import JobPosition

        self.assign(self.branch)
        admin = self.create_delegated_security_admin()

        position = JobPosition.objects.create(
            business_entity=self.business,
            code="ordinary-position",
            title="Ordinary Position",
        )

        assignment = assign_position(
            actor=admin,
            business_entity=self.business,
            membership_id=self.member.pk,
            position_id=position.pk,
        )

        self.assertEqual(assignment.position_id, position.pk)
        self.assertIsNone(assignment.ended_at)

    def test_delegated_admin_cannot_clear_historical_page_override(self):
        from django.core.exceptions import ValidationError
        from apps.accounts.personnel_lifecycle import reopen_personnel

        admin = self.create_delegated_security_admin()
        self.assign(self.branch)
        self.deactivate_personnel_account()
        self.create_granular_overrides()
        self.member.capability_overrides.all().delete()

        before = AuditLog.objects.count()

        with self.assertRaisesMessage(
            ValidationError,
            "The owner or platform must review this account",
        ):
            reopen_personnel(
                actor=admin,
                membership=self.member,
            )

        self.member.refresh_from_db()
        self.assertEqual(self.member.lifecycle_status, "inactive")
        self.assertEqual(self.member.page_overrides.count(), 1)
        self.assertEqual(AuditLog.objects.count(), before)

    def test_delegated_admin_cannot_clear_historical_capability_override(self):
        from django.core.exceptions import ValidationError
        from apps.accounts.personnel_lifecycle import reopen_personnel

        admin = self.create_delegated_security_admin()
        self.assign(self.branch)
        self.deactivate_personnel_account()
        self.create_granular_overrides()
        self.member.page_overrides.all().delete()

        before = AuditLog.objects.count()

        with self.assertRaisesMessage(
            ValidationError,
            "The owner or platform must review this account",
        ):
            reopen_personnel(
                actor=admin,
                membership=self.member,
            )

        self.member.refresh_from_db()
        self.assertEqual(self.member.lifecycle_status, "inactive")
        self.assertEqual(self.member.capability_overrides.count(), 1)
        self.assertEqual(AuditLog.objects.count(), before)

    def test_delegated_admin_can_reopen_clean_account(self):
        from apps.accounts.personnel_lifecycle import reopen_personnel

        admin = self.create_delegated_security_admin()
        self.assign(self.branch)
        self.deactivate_personnel_account()

        reopen_personnel(
            actor=admin,
            membership=self.member,
        )

        self.member.refresh_from_db()
        self.worker.refresh_from_db()

        self.assertEqual(self.member.lifecycle_status, "pending")
        self.assertFalse(self.member.is_active)
        self.assertFalse(self.worker.is_active)
        self.assertFalse(self.worker.has_usable_password())

    def test_delegated_admin_cannot_replace_with_granted_position(self):
        from apps.organization.services import (
            assign_position,
            replace_position,
        )
        from apps.organization.models import (
            JobPosition,
            PersonnelPositionAssignment,
        )

        self.assign(self.branch)
        admin = self.create_delegated_security_admin()
        privileged = self.create_shared_granted_position()

        ordinary = JobPosition.objects.create(
            business_entity=self.business,
            code="ordinary-security",
            title="Ordinary Security Position",
        )

        original = assign_position(
            actor=self.owner,
            business_entity=self.business,
            membership_id=self.member.pk,
            position_id=ordinary.pk,
        )

        with self.assertRaises(PermissionDenied):
            replace_position(
                actor=admin,
                business_entity=self.business,
                membership_id=self.member.pk,
                position_id=privileged.pk,
                expected_assignment_id=original.pk,
            )

        original.refresh_from_db()
        self.assertIsNone(original.ended_at)

        self.assertEqual(
            PersonnelPositionAssignment.objects.get(
                membership=self.member,
                ended_at__isnull=True,
            ).pk,
            original.pk,
        )

    def test_bulk_replacement_cannot_bypass_granular_restrictions(self):
        from apps.organization.services import (
            assign_position,
            bulk_assign_position,
        )
        from apps.organization.models import (
            JobPosition,
            PersonnelPositionAssignment,
        )

        self.assign(self.branch)
        admin = self.create_delegated_security_admin()
        privileged = self.create_shared_granted_position()

        ordinary = JobPosition.objects.create(
            business_entity=self.business,
            code="ordinary-bulk",
            title="Ordinary Bulk Position",
        )

        original = assign_position(
            actor=self.owner,
            business_entity=self.business,
            membership_id=self.member.pk,
            position_id=ordinary.pk,
        )

        with self.assertRaises(PermissionDenied):
            bulk_assign_position(
                actor=admin,
                business_entity=self.business,
                position_id=privileged.pk,
                expected_assignments={
                    self.member.pk: original.pk,
                },
                confirm_replacements=True,
            )

        original.refresh_from_db()
        self.assertIsNone(original.ended_at)

        self.assertEqual(
            PersonnelPositionAssignment.objects.get(
                membership=self.member,
                ended_at__isnull=True,
            ).position_id,
            ordinary.pk,
        )

    def test_position_page_replacement_waits_for_business_lock(self):
        from unittest.mock import patch
        from apps.organization.page_assignments import (
            replace_position_pages,
        )

        position = self.create_shared_granted_position()
        page_key = position.page_grants.get().page_id

        with patch(
            "apps.organization.page_assignments.editable_pages",
            return_value={page_key},
        ):
            self.assert_branch_writer_waits(
                lambda: replace_position_pages(
                    actor=self.owner,
                    business_id=self.business.pk,
                    position_id=position.pk,
                    page_keys=[],
                    expected_selected={page_key},
                    expected_editable={page_key},
                )
            )

        self.assertFalse(
            position.page_grants.filter(
                is_allowed=True,
            ).exists()
        )

    def test_position_capability_replacement_waits_for_business_lock(self):
        from apps.organization.capability_assignments import (
            replace_position_capabilities,
        )

        position = self.create_shared_granted_position()

        self.assert_branch_writer_waits(
            lambda: replace_position_capabilities(
                actor=self.owner,
                business_id=self.business.pk,
                position_id=position.pk,
                capability_ids=[],
            )
        )

        self.assertFalse(
            position.capability_grants.filter(
                is_active=True,
            ).exists()
        )

    def test_stale_position_page_replacement_is_rejected(self):
        from unittest.mock import patch
        from django.core.exceptions import ValidationError
        from apps.organization.page_assignments import (
            replace_position_pages,
        )

        position = self.create_shared_granted_position()
        page_key = position.page_grants.get().page_id

        args = dict(
            actor=self.owner,
            business_id=self.business.pk,
            position_id=position.pk,
            expected_selected={page_key},
            expected_editable={page_key},
        )

        with patch(
            "apps.organization.page_assignments.editable_pages",
            return_value={page_key},
        ):
            replace_position_pages(
                **args,
                page_keys=[],
            )

            with self.assertRaises(ValidationError):
                replace_position_pages(
                    **args,
                    page_keys=[page_key],
                )

        self.assertFalse(
            position.page_grants.filter(
                is_allowed=True,
            ).exists()
        )

    def create_subscription_security_fixture(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.core.models import (
            BusinessSubscription,
            SubscriptionPlan,
        )
        from apps.core.registry import synchronize

        synchronize(dry_run=False)

        plan = SubscriptionPlan.objects.create(
            code="security-renewal",
            version=1,
            price=999,
            cycle="monthly",
        )

        plan.modules.add("aes.retail.catalog")

        now = timezone.now()

        return BusinessSubscription.objects.create(
            business=self.business,
            plan=plan,
            starts_at=now - timedelta(days=1),
            ends_at=now + timedelta(days=30),
        )

    def test_cli_module_suspension_waits_for_business_lock(self):
        from io import StringIO
        from django.core.management import call_command

        subscription = self.create_subscription_security_fixture()

        self.assert_branch_writer_waits(
            lambda: call_command(
                "set_module_availability",
                business=self.business.pk,
                module="aes.retail.catalog",
                operation="suspend",
                reason="Transaction security test.",
                apply=True,
                stdout=StringIO(),
            )
        )

        self.assertTrue(
            subscription.suspended_modules.filter(
                pk="aes.retail.catalog",
            ).exists()
        )

    def test_cli_module_resumption_waits_for_business_lock(self):
        from io import StringIO
        from django.core.management import call_command

        subscription = self.create_subscription_security_fixture()

        subscription.suspended_modules.add(
            "aes.retail.catalog",
        )

        self.assert_branch_writer_waits(
            lambda: call_command(
                "set_module_availability",
                business=self.business.pk,
                module="aes.retail.catalog",
                operation="resume",
                reason="Transaction security test.",
                apply=True,
                stdout=StringIO(),
            )
        )

        self.assertFalse(
            subscription.suspended_modules.filter(
                pk="aes.retail.catalog",
            ).exists()
        )

    def test_cli_module_suspension_rolls_back(self):
        from io import StringIO
        from django.core.management import call_command
        from apps.core.transaction_security import (
            coordinated_business_transaction,
        )

        subscription = self.create_subscription_security_fixture()

        with self.assertRaises(RuntimeError):
            with coordinated_business_transaction(
                self.business.pk,
            ):
                call_command(
                    "set_module_availability",
                    business=self.business.pk,
                    module="aes.retail.catalog",
                    operation="suspend",
                    reason="Rollback security test.",
                    apply=True,
                    stdout=StringIO(),
                )

                raise RuntimeError("Rollback subscription change.")

        self.assertFalse(
            subscription.suspended_modules.filter(
                pk="aes.retail.catalog",
            ).exists()
        )

    def test_cli_module_preview_does_not_suspend(self):
        from io import StringIO
        from django.core.management import call_command

        subscription = self.create_subscription_security_fixture()

        call_command(
            "set_module_availability",
            business=self.business.pk,
            module="aes.retail.catalog",
            operation="suspend",
            reason="Preview security test.",
            stdout=StringIO(),
        )

        self.assertFalse(
            subscription.suspended_modules.filter(
                pk="aes.retail.catalog",
            ).exists()
        )

    def test_billing_processing_waits_for_business_lock(self):
        from django.test import RequestFactory
        from django.utils import timezone
        from unittest.mock import patch
        from apps.accounts.models import User
        from apps.core.billing import _process
        from apps.core.models import BillingStatement

        subscription = self.create_subscription_security_fixture()

        platform = User.objects.create_superuser(
            username="subscription-security-platform",
            email="subscription-security@example.test",
            password="Strong-example!42",
        )

        bill = BillingStatement.objects.create(
            subscription=subscription,
            plan=subscription.plan,
            amount=subscription.plan.price,
            cycle=subscription.plan.cycle,
            previous_end=subscription.ends_at,
            due=timezone.localdate(),
            instructions="Security test payment.",
        )

        previous_end = subscription.ends_at

        def renew():
            request = RequestFactory().post(
                "/subscriptions/statement/",
                {"operation": "submit"},
            )

            request.user = User.objects.get(pk=platform.pk)

            _process(
                request,
                bill.pk,
                subscription.pk,
                {
                    "amount": bill.amount,
                    "method": "cash",
                    "reference": "SECURITY-RENEWAL-001",
                },
                [],
            )

        with patch("apps.core.billing.notify"):
            self.assert_branch_writer_waits(renew)

        subscription.refresh_from_db()
        bill.refresh_from_db()

        self.assertEqual(bill.status, "paid")
        self.assertGreater(
            subscription.ends_at,
            previous_end,
        )

        self.assertEqual(
            bill.renewed_until,
            subscription.ends_at,
        )

    def subscription_platform_request(self, data):
        from django.test import RequestFactory
        from django.contrib.messages.storage.fallback import (
            FallbackStorage,
        )
        from apps.accounts.models import User

        platform, _ = User.objects.get_or_create(
            username="subscription-writer-platform",
            defaults={
                "email": "subscription-writer@example.test",
                "is_staff": True,
                "is_superuser": True,
                "is_active": True,
            },
        )

        request = RequestFactory().post(
            "/subscriptions/security-test/",
            data=data,
        )

        request.user = platform
        request.session = {}
        request._messages = FallbackStorage(request)

        return request

    def assert_registry_writer_waits(self, operation):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from django.db import (
            connections,
            close_old_connections,
            transaction,
        )
        from apps.core.models import RegisteredModule

        attempting = Event()
        acquired = Event()
        completed = Event()

        table = RegisteredModule._meta.db_table.upper()

        def observe(execute, sql, params, many, context):
            locking = (
                table in sql.upper()
                and "FOR UPDATE" in sql.upper()
            )

            if locking:
                attempting.set()

            result = execute(sql, params, many, context)

            if locking:
                acquired.set()

            return result

        def worker():
            close_old_connections()

            try:
                with connections["default"].execute_wrapper(
                    observe,
                ):
                    operation()

                completed.set()
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                list(
                    RegisteredModule.objects
                    .select_for_update()
                    .order_by("pk")
                    .values_list("pk", flat=True)
                )

                future = executor.submit(worker)

                self.assertTrue(attempting.wait(10))
                self.assertFalse(acquired.wait(0.5))
                self.assertFalse(completed.is_set())

            future.result(timeout=15)

        self.assertTrue(acquired.is_set())
        self.assertTrue(completed.is_set())

    def test_plan_publication_waits_for_registry_lock(self):
        from unittest.mock import patch
        from django.template.response import TemplateResponse
        from apps.core import subscriptions

        self.create_subscription_security_fixture()

        def publish():
            request = self.subscription_platform_request({
                "code": "security-new-plan",
                "version": "1",
                "modules": ["aes.retail.catalog"],
            })

            with patch(
                "apps.core.subscriptions.render",
                side_effect=lambda request, template, context:
                    TemplateResponse(request, template, context),
            ):
                response = subscriptions.publish(request)

            self.assertEqual(response.status_code, 200)

        self.assert_registry_writer_waits(publish)

    def test_plan_deletion_waits_for_registry_lock(self):
        from unittest.mock import patch
        from django.template.response import TemplateResponse
        from apps.core import subscriptions
        from apps.core.models import SubscriptionPlan

        self.create_subscription_security_fixture()

        plan = SubscriptionPlan.objects.create(
            code="security-unused-plan",
            version=1,
        )

        def delete():
            request = self.subscription_platform_request({})

            with patch(
                "apps.core.subscriptions.render",
                side_effect=lambda request, template, context:
                    TemplateResponse(request, template, context),
            ):
                response = subscriptions.delete_plan(
                    request,
                    plan.pk,
                )

            self.assertEqual(response.status_code, 200)

        self.assert_registry_writer_waits(delete)

        self.assertTrue(
            SubscriptionPlan.objects.filter(
                pk=plan.pk,
            ).exists()
        )

    def test_subscription_management_waits_for_business_lock(self):
        from unittest.mock import patch
        from django.template.response import TemplateResponse
        from apps.core import subscriptions

        subscription = self.create_subscription_security_fixture()

        def manage():
            request = self.subscription_platform_request({
                "plan": str(subscription.plan_id),
                "state": "paused",
                "ends_at": "",
                "reason": "Security coordination review.",
            })

            with patch(
                "apps.core.subscriptions.render",
                side_effect=lambda request, template, context:
                    TemplateResponse(request, template, context),
            ):
                response = subscriptions.manage(
                    request,
                    self.business.pk,
                )

            self.assertEqual(response.status_code, 200)

        self.assert_branch_writer_waits(manage)

        subscription.refresh_from_db()
        self.assertTrue(subscription.is_active)

    def test_billing_issuance_waits_for_business_lock(self):
        from django.utils import timezone
        from apps.core.billing import issue
        from apps.core.models import BillingStatement

        subscription = self.create_subscription_security_fixture()

        def create_statement():
            request = self.subscription_platform_request({
                "plan": str(subscription.plan_id),
                "end": subscription.ends_at.isoformat(),
                "due": timezone.localdate().isoformat(),
                "instructions": "Security renewal test.",
            })

            response = issue(
                request,
                self.business.pk,
            )

            self.assertEqual(response.status_code, 302)

        self.assert_branch_writer_waits(create_statement)

        self.assertEqual(
            BillingStatement.objects.filter(
                subscription=subscription,
                status="open",
            ).count(),
            1,
        )
