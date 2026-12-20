"""Rehearse the additive ERP upgrade only inside Django's disposable test database."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    BusinessEntityMembership, BusinessEntityStaffMembership, PersonnelPermissionOverride,
    User, UserStoreAssignment,
)
from apps.core.entitlements import module_status
from apps.core.functional_roles import preview_actions
from apps.core.management.commands.audit_erp_foundation import foundation_counts
from apps.core.models import BranchRoleAssignment, BusinessRole, BusinessSubscription, RegisteredModule
from apps.core.registry import synchronize
from apps.organization.models import JobPosition, PersonnelPositionAssignment
from apps.stores.models import BusinessEntity, Store, Warehouse


class PopulatedUpgradeTests(TransactionTestCase):
    def test_existing_businesses_keep_data_without_implicit_grants(self):
        executor = MigrationExecutor(connection)
        original = executor.loader.graph.leaf_nodes()
        before = [("core", None)]
        plan = executor.migration_plan(before)
        self.assertEqual(
            [(m.app_label, m.name) for m, backwards in plan],
            [("core", "0012_subscription_presentation"), ("core", "0011_chat_media"), ("core", "0010_collaboration"), ("core", "0009_workspace_notifications"), ("core", "0008_application_directory"),
             ("core", "0007_public_plans_requests_and_billing_notices"), ("core", "0006_payment_attachments"), ("core", "0005_subscription_billing"), ("core", "0004_position_role_recommendations"), ("core", "0003_scoped_roles"),
             ("core", "0002_business_subscriptions"), ("core", "0001_initial")],
            "Review the rehearsal scope when changing core dependencies.",
        )
        try:
            executor.migrate(before)
            self.assertNotIn(RegisteredModule._meta.db_table, connection.introspection.table_names())
            scopes = []
            for code in ("ONE", "TWO"):
                owner = User.objects.create_user(username=code, email=f"{code}@example.test")
                business = create_business_entity(owner=owner, code=code, registered_name=code)
                branch = Store.objects.create(name="Main", code=code, business_entity=business)
                Warehouse.objects.create(store=branch, code=code, name="Floor", is_default=True)
                staff = User.objects.create_user(
                    username=f"staff{code}", email=f"staff{code}@example.test", store=branch,
                )
                UserStoreAssignment.objects.create(user=staff, store=branch)
                member = BusinessEntityStaffMembership.objects.create(
                    user=staff, created_by=owner, business_entity=business, role="Cashier",
                    employee_id="E001", restricted_login=True,
                )
                PersonnelPermissionOverride.objects.create(
                    membership=member, code="use_pos", decision="deny",
                )
                position = JobPosition.objects.create(business_entity=business, code="POS", title="Cashier")
                PersonnelPositionAssignment.objects.create(membership=member, position=position)
                scopes.append(dict(business_id=business.pk, branch_id=branch.pk, member_id=member.pk))

            def snapshot():
                return {
                    model._meta.label: list(model.objects.order_by("pk").values())
                    for model in (BusinessEntity, BusinessEntityMembership, Store, Warehouse,
                                  User, UserStoreAssignment, BusinessEntityStaffMembership,
                                  PersonnelPermissionOverride, JobPosition, PersonnelPositionAssignment)
                }

            baseline = snapshot()
            counts = foundation_counts()
            self.assertFalse(any(counts["findings"].values()))
        finally:
            MigrationExecutor(connection).migrate(original)

        self.assertEqual(snapshot(), baseline)
        self.assertFalse(RegisteredModule.objects.exists())
        synchronize(dry_run=False)
        self.assertEqual(synchronize(), [])
        self.assertEqual(counts, foundation_counts())
        for model in (BusinessSubscription, BusinessRole, BranchRoleAssignment, BusinessRole.recommended_for.through):
            self.assertFalse(model.objects.exists())
        for scope in scopes:
            self.assertFalse(preview_actions(**scope))
            self.assertFalse(module_status(business_id=scope["business_id"], key="aes.retail.pos").entitled)
        self.assertEqual(snapshot(), baseline)
