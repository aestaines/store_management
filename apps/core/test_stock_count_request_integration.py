from django.test import TestCase
from django.urls import resolve, reverse

from apps.core import (
    test_dynamic_request_integration as fixtures,
)
from apps.core.action_registry import INVENTORY
from apps.core.models import (
    RegisteredPage,
    PageRoute,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)
from apps.core.stock_count_request_access import (
    resolve_stock_count_request_access,
)
from apps.inventory.models import (
    Batch,
    StockCount,
    StockCountItem,
    StockLevel,
    StockMovement,
)
from apps.organization.models import (
    JobPositionCapability,
    JobPositionPageAccess,
    PersonnelCapabilityOverride,
    PersonnelPageOverride,
)
from apps.stores.models import Store, Warehouse


class StockCountRequestIntegrationTests(TestCase):

    MODULE = INVENTORY

    def setUp(self):
        fixtures.DynamicRequestIntegrationTests.setUp(self)

        self.inventory_module = self.module

        self.count_page, _ = (
            RegisteredPage.objects.update_or_create(
                key="inventory.counts",
                defaults={
                    "module": self.inventory_module,
                    "label": "Stock counts",
                    "is_active": True,
                },
            )
        )

        PageRoute.objects.update_or_create(
            route_name="inventory:count_detail",
            slug="",
            defaults={"page": self.count_page},
        )

        self.count_page_grant = (
            JobPositionPageAccess.objects.create(
                position=self.position,
                page=self.count_page,
                is_allowed=True,
            )
        )

        resource, _ = ModuleResource.objects.get_or_create(
            module=self.inventory_module,
            code="counts",
            defaults={"name": "Stock counts"},
        )

        self.count_capabilities = {}

        for code in ("view", "create", "update", "apply", "cancel"):
            action, _ = CapabilityAction.objects.get_or_create(
                code=code,
                defaults={"name": code.title()},
            )

            capability, _ = (
                ResourceCapability.objects.get_or_create(
                    resource=resource,
                    action=action,
                )
            )

            if not capability.is_active:
                capability.is_active = True
                capability.save(update_fields=["is_active"])

            self.count_capabilities[code] = capability

        self.count_warehouse = Warehouse.objects.create(
            store=self.branch,
            code="COUNT-WH",
            name="Stock Count Warehouse",
            is_active=True,
            is_default=False,
        )

        self.foreign_warehouse = Warehouse.objects.create(
            store=self.other_branch,
            code="FOREIGN-COUNT",
            name="Foreign Count Warehouse",
            is_active=True,
            is_default=False,
        )

        self.count = StockCount.objects.create(
            warehouse=self.count_warehouse,
            created_by=self.staff,
        )

        self.count_item = StockCountItem.objects.create(
            count=self.count,
            variant=self.variant,
            expected_quantity="10.000",
            counted_quantity="8.000",
        )

        self.stock_level = StockLevel.objects.create(
            warehouse=self.count_warehouse,
            variant=self.variant,
            quantity="10.000",
        )

        self.foreign_count = StockCount.objects.create(
            warehouse=self.foreign_warehouse,
            created_by=self.owner,
        )

    # Reuse the helper methods required by the fixture.
    make_product = (
        fixtures.DynamicRequestIntegrationTests.make_product
    )

    make_variant = (
        fixtures.DynamicRequestIntegrationTests.make_variant
    )

    def grant_count_capability(self, code):
        return JobPositionCapability.objects.create(
            position=self.position,
            capability=self.count_capabilities[code],
            is_active=True,
        )

    def authorize(
        self,
        operation="save",
        count=None,
        actor=None,
        branch=None,
        extra=None,
        method="POST",
    ):
        count = count or self.count

        url = reverse(
            "inventory:count_detail",
            kwargs={"pk": count.pk},
        )

        data = {"action": operation}
        data.update(extra or {})

        if method == "POST":
            request = self.factory.post(url, data)
        else:
            request = self.factory.get(url, data)

        request.user = actor or self.staff

        request.session = {
            "workspace_branch": (
                branch or self.branch
            ).pk,
        }

        request.resolver_match = resolve(url)

        return resolve_stock_count_request_access(request)

    def test_save_with_update_permission(self):
        self.grant_count_capability("update")
        self.assertTrue(self.authorize("save").granted)

    def test_save_without_update_permission(self):
        self.assertFalse(self.authorize("save").granted)

    def test_view_permission_does_not_grant_save(self):
        self.grant_count_capability("view")
        self.assertFalse(self.authorize("save").granted)

    def test_apply_requires_both_permissions(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        self.assertTrue(self.authorize("apply").granted)

    def test_update_only_cannot_apply(self):
        self.grant_count_capability("update")

        self.assertFalse(self.authorize("apply").granted)

    def test_apply_only_cannot_apply(self):
        self.grant_count_capability("apply")

        self.assertFalse(self.authorize("apply").granted)

    def test_apply_only_cannot_save(self):
        self.grant_count_capability("apply")

        self.assertFalse(self.authorize("save").granted)

    def test_cancel_with_cancel_permission(self):
        self.grant_count_capability("cancel")

        self.assertTrue(self.authorize("cancel").granted)

    def test_update_permission_cannot_cancel(self):
        self.grant_count_capability("update")

        self.assertFalse(self.authorize("cancel").granted)

    def test_cancel_permission_cannot_save(self):
        self.grant_count_capability("cancel")

        self.assertFalse(self.authorize("save").granted)

    def test_missing_page_permission(self):
        self.grant_count_capability("update")
        self.count_page_grant.delete()

        self.assertFalse(self.authorize("save").granted)

    def test_individual_page_deny(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        PersonnelPageOverride.objects.create(
            membership=self.member,
            page=self.count_page,
            decision="deny",
        )

        self.assertFalse(self.authorize("apply").granted)

    def test_individual_update_deny_blocks_apply(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.count_capabilities["update"],
            decision="deny",
        )

        decision = self.authorize("apply")

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_individual_apply_deny_blocks_apply(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.count_capabilities["apply"],
            decision="deny",
        )

        self.assertFalse(self.authorize("apply").granted)
        self.assertTrue(self.authorize("save").granted)

    def test_individual_allow_completes_required_actions(self):
        self.grant_count_capability("update")

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.count_capabilities["apply"],
            decision="allow",
        )

        self.assertTrue(self.authorize("apply").granted)

    def test_foreign_business_count_denied(self):
        self.grant_count_capability("update")

        self.assertFalse(
            self.authorize(
                "save",
                count=self.foreign_count,
            ).granted
        )

    def test_owner_cannot_mutate_foreign_workspace_count(self):
        self.assertFalse(
            self.authorize(
                "save",
                count=self.foreign_count,
                actor=self.owner,
            ).granted
        )

    def test_same_business_other_branch_denied(self):
        self.grant_count_capability("update")

        second_branch = Store.objects.create(
            business_entity=self.business,
            code="COUNT-SECOND",
            name="Second Count Branch",
            is_active=True,
        )

        warehouse = Warehouse.objects.create(
            store=second_branch,
            code="SECOND-COUNT",
            name="Second Branch Warehouse",
            is_active=True,
        )

        count = StockCount.objects.create(
            warehouse=warehouse,
        )

        self.assertFalse(
            self.authorize(
                "save",
                count=count,
                actor=self.owner,
            ).granted
        )

    def test_inactive_warehouse_denied(self):
        self.grant_count_capability("update")

        self.count_warehouse.is_active = False
        self.count_warehouse.save(
            update_fields=["is_active"]
        )

        self.assertFalse(self.authorize("save").granted)

    def test_applied_count_denied(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        self.count.status = StockCount.Status.APPLIED
        self.count.save(update_fields=["status"])

        self.assertFalse(self.authorize("apply").granted)

    def test_cancelled_count_denied(self):
        self.grant_count_capability("update")

        self.count.status = StockCount.Status.CANCELLED
        self.count.save(update_fields=["status"])

        self.assertFalse(self.authorize("save").granted)

    def test_foreign_business_item_denied(self):
        self.grant_count_capability("update")

        StockCountItem.objects.create(
            count=self.count,
            variant=self.foreign_variant,
            expected_quantity="1.000",
        )

        decision = self.authorize("save")

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "invalid_count_items",
        )

    def test_mismatched_batch_denied(self):
        self.grant_count_capability("update")

        batch = Batch.objects.create(
            variant=self.inactive_variant,
            batch_number="WRONG-COUNT-BATCH",
        )

        self.count_item.batch = batch
        self.count_item.save(update_fields=["batch"])

        decision = self.authorize("save")

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "invalid_count_items",
        )

    def test_matching_batch_allowed(self):
        self.grant_count_capability("update")

        batch = Batch.objects.create(
            variant=self.variant,
            batch_number="VALID-COUNT-BATCH",
        )

        self.count_item.batch = batch
        self.count_item.save(update_fields=["batch"])

        self.assertTrue(self.authorize("save").granted)

    def test_suspended_inventory_denied(self):
        self.grant_count_capability("update")

        self.subscription.suspended_modules.add(
            self.inventory_module
        )

        self.assertFalse(self.authorize("save").granted)

    def test_inactive_subscription_denied(self):
        self.grant_count_capability("update")

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(self.authorize("save").granted)

    def test_inactive_apply_capability_denied(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        capability = self.count_capabilities["apply"]
        capability.is_active = False
        capability.save(update_fields=["is_active"])

        self.assertFalse(self.authorize("apply").granted)

    def test_forged_status_cannot_reopen_count(self):
        self.grant_count_capability("update")

        self.count.status = StockCount.Status.CANCELLED
        self.count.save(update_fields=["status"])

        self.assertFalse(
            self.authorize(
                "save",
                extra={"status": "open"},
            ).granted
        )

    def test_forged_scope_cannot_authorize_foreign_count(self):
        self.grant_count_capability("update")

        self.assertFalse(
            self.authorize(
                "save",
                count=self.foreign_count,
                extra={
                    "business_id": self.business.pk,
                    "branch_id": self.branch.pk,
                    "warehouse_id": self.count_warehouse.pk,
                },
            ).granted
        )

    def test_ambiguous_operation_denied(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")

        self.assertFalse(
            self.authorize(["save", "apply"]).granted
        )

    def test_platform_administrator_denied(self):
        self.assertFalse(
            self.authorize(
                "save",
                actor=self.platform,
            ).granted
        )

    def test_owner_authorized_for_own_workspace(self):
        self.assertTrue(
            self.authorize(
                "apply",
                actor=self.owner,
            ).granted
        )

    def test_get_is_not_mutation_authorization(self):
        self.grant_count_capability("update")

        self.assertFalse(
            self.authorize(
                "save",
                method="GET",
            ).granted
        )

    def test_unsynchronized_route_denied(self):
        self.grant_count_capability("update")

        PageRoute.objects.filter(
            route_name="inventory:count_detail",
        ).delete()

        self.assertFalse(self.authorize("save").granted)

    def test_authorization_does_not_change_inventory(self):
        self.grant_count_capability("update")
        self.grant_count_capability("apply")
        self.grant_count_capability("cancel")

        movement_count = StockMovement.objects.count()

        for operation in ("save", "apply", "cancel"):
            with self.subTest(operation=operation):
                self.assertTrue(
                    self.authorize(
                        operation,
                        extra={
                            f"counted_{self.count_item.pk}": "3",
                        },
                    ).granted
                )

        self.count.refresh_from_db()
        self.count_item.refresh_from_db()
        self.stock_level.refresh_from_db()

        self.assertEqual(
            self.count.status,
            StockCount.Status.OPEN,
        )

        self.assertIsNone(self.count.applied_at)

        self.assertEqual(
            str(self.count_item.counted_quantity),
            "8.000",
        )

        self.assertEqual(
            str(self.stock_level.quantity),
            "10.000",
        )

        self.assertEqual(
            StockMovement.objects.count(),
            movement_count,
        )

