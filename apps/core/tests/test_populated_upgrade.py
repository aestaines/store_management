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
from apps.core.models import BranchRoleAssignment, BusinessRole, BusinessSubscription, PlanChangeRequest, RegisteredModule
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
            [("organization", "0009_personnel_capability_override"), ("organization", "0008_page_access"), ("organization", "0007_job_position_capability"), ("core", "0027_initial_subscription_payment"), ("core", "0026_upgrade_statement"), ("core", "0025_subscription_closure"), ("core", "0024_plan_change_request"), ("core", "0023_administrator_capability_grant"), ("core", "0022_administrator_page_grant"), ("core", "0021_page_registry"), ("core", "0020_resource_capability"), ("core", "0019_capability_action"), ("core", "0018_module_resource"), ("core", "0017_menu_item"), ("core", "0016_module_availability_and_sidebar"), ("core", "0015_cashier_approval"), ("core", "0014_branch_role_approval"), ("core", "0013_rich_mail"), ("core", "0012_subscription_presentation"),
             ("core", "0011_chat_media"), ("core", "0010_collaboration"), ("core", "0009_workspace_notifications"), ("core", "0008_application_directory"),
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

            # Insert a pre-editor message using the historical schema.
            previous = [("core", "0012_subscription_presentation")]
            upgrade = MigrationExecutor(connection)
            upgrade.migrate(previous)
            historical = upgrade.loader.project_state(previous).apps
            historical.get_model("core", "RegisteredModule").objects.create(
                key="aes.retail.pos", plugin="aes.retail", definition={}, available=True,
                label_override="Main till", sort_order=9,
            )
            old_mail = historical.get_model("core", "InternalMail").objects.create(
                business_id=business.pk, sender_id=owner.pk, subject="Legacy mail",
                body="**Original** message", folder="sent",
            )
            old_mail.recipients.add(staff.pk)
            historical.get_model("core", "MailDelivery").objects.create(
                mail_id=old_mail.pk, business_id=business.pk, recipient_id=staff.pk,
            )
        finally:
            MigrationExecutor(connection).migrate(original)

        from apps.core.models import CapabilityAction, InternalMail, MenuItem, ModuleResource, ResourceCapability

        self.assertFalse(MenuItem.objects.exists())
        self.assertFalse(ModuleResource.objects.exists())
        self.assertFalse(CapabilityAction.objects.exists())
        self.assertFalse(ResourceCapability.objects.exists())
        from apps.organization.models import JobPositionCapability, JobPositionPageAccess, PersonnelPageOverride, PersonnelCapabilityOverride
        from apps.core.models import AdministratorCapabilityGrant, AdministratorPageGrant, RegisteredPage, PageRoute
        for model in (JobPositionCapability, JobPositionPageAccess, PersonnelPageOverride, PersonnelCapabilityOverride, RegisteredPage, PageRoute, AdministratorPageGrant, AdministratorCapabilityGrant):
            self.assertFalse(model.objects.exists())

        upgraded = InternalMail.objects.get(pk=old_mail.pk)
        self.assertEqual(upgraded.body, "**Original** message")
        self.assertEqual(upgraded.rich_body, "")
        self.assertEqual(upgraded.recipients.get().pk, staff.pk)
        self.assertEqual(upgraded.deliveries.get().recipient_id, staff.pk)
        for relation in (upgraded.cc, upgraded.bcc, upgraded.attachments):
            self.assertFalse(relation.exists())
        self.assertEqual(snapshot(), baseline)
        prior = RegisteredModule.objects.get()
        self.assertTrue(prior.enabled)
        self.assertEqual((prior.label_override, prior.sort_order, prior.sidebar_group), ("Main till", 9, ""))
        synchronize(dry_run=False)
        self.assertEqual(synchronize(), [])
        self.assertEqual(counts, foundation_counts())
        for model in (PlanChangeRequest, BusinessSubscription, BusinessRole, BranchRoleAssignment, BusinessRole.recommended_for.through):
            self.assertFalse(model.objects.exists())
        for scope in scopes:
            self.assertFalse(preview_actions(**scope))
            self.assertFalse(module_status(business_id=scope["business_id"], key="aes.retail.pos").entitled)
        self.assertEqual(snapshot(), baseline)

    def test_existing_paid_statement_and_active_subscription_survive_initial_payment_migration(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.core.models import BillingStatement, SubscriptionPayment, SubscriptionPlan

        owner = User.objects.create_user(username="migration-owner", email="migration@example.test")
        business = create_business_entity(owner=owner, code="MIGRATION", registered_name="Migration Market")
        plan = SubscriptionPlan.objects.create(code="legacy", version=1, price=999, cycle="monthly")
        now = timezone.now().replace(microsecond=0)
        sub = BusinessSubscription.objects.create(business=business, plan=plan, starts_at=now,
                                                 ends_at=now + timedelta(days=30))
        bill = BillingStatement.objects.create(subscription=sub, plan=plan, amount=plan.price,
            cycle="monthly", due=timezone.localdate(), previous_end=now, status="paid", renewed_until=sub.ends_at)
        payment = SubscriptionPayment.objects.create(statement=bill, submitted_by=owner,
            reviewed_by=owner, reviewed_at=now, reference="LEGACY-123", method="bank", verified_key="bank:LEGACY-123")
        original = MigrationExecutor(connection).loader.graph.leaf_nodes()
        try:
            MigrationExecutor(connection).migrate([("core", "0026_upgrade_statement")])
        finally:
            MigrationExecutor(connection).migrate(original)
        sub.refresh_from_db()
        bill.refresh_from_db()
        payment.refresh_from_db()
        self.assertTrue(sub.is_active)
        self.assertFalse(sub.initial_payment_pending)
        self.assertFalse(bill.initial_payment)
        self.assertEqual(sub.ends_at, now + timedelta(days=30))
        self.assertEqual((bill.status, bill.renewed_until, payment.verified_key), ("paid", sub.ends_at, "bank:LEGACY-123"))
