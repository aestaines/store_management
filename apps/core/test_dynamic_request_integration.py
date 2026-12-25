from unittest.mock import patch

from django.test import TestCase, RequestFactory
from django.urls import resolve, reverse

from apps.catalog.models import (
    Category,
    Product,
    ProductVariant,
    UnitOfMeasurement,
)
from apps.core import (
    test_combined_authorization_integration as fixtures,
)
from apps.core.action_registry import INVENTORY, CATALOG
from apps.core.dynamic_request_access import (
    resolve_dynamic_request_access,
)
from apps.core.entitlements import (
    deployment_catalog,
    module_status,
    required_modules,
)
from apps.core.models import (
    RegisteredModule,
    RegisteredPage,
    PageRoute,
    ModuleResource,
    CapabilityAction,
    ResourceCapability,
)
from apps.organization.models import (
    JobPositionPageAccess,
    JobPositionCapability,
    PersonnelCapabilityOverride,
    PersonnelPageOverride,
)


class DynamicRequestIntegrationTests(TestCase):

    MODULE = INVENTORY

    def setUp(self):
        fixtures.CombinedAuthorizationIntegrationTests.setUp(self)

        self.factory = RequestFactory()

        self.catalog = RegisteredModule.objects.get(
            pk=CATALOG,
        )

        dependencies = required_modules(
            CATALOG,
            deployment_catalog(),
        )

        self.plan.modules.add(*dependencies)

        self.catalog_page, _ = (
            RegisteredPage.objects.update_or_create(
                key="catalog.products",
                defaults={
                    "module": self.catalog,
                    "label": "Products",
                    "is_active": True,
                },
            )
        )

        for route in (
            "catalog:product_toggle",
            "catalog:variant_toggle",
            "catalog:product_bulk_status",
        ):
            PageRoute.objects.update_or_create(
                route_name=route,
                slug="",
                defaults={"page": self.catalog_page},
            )

        self.catalog_page_grant = (
            JobPositionPageAccess.objects.create(
                position=self.position,
                page=self.catalog_page,
                is_allowed=True,
            )
        )

        self.capabilities = {}

        for resource_code, actions in (
            (
                "products",
                (
                    "activate",
                    "deactivate",
                    "bulk_activate",
                    "bulk_deactivate",
                ),
            ),
            (
                "variants",
                ("activate", "deactivate"),
            ),
        ):
            resource, _ = ModuleResource.objects.get_or_create(
                module=self.catalog,
                code=resource_code,
                defaults={"name": resource_code.title()},
            )

            for code in actions:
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

                self.capabilities[
                    f"{resource_code}.{code}"
                ] = capability

        self.category = Category.objects.create(
            name="Dynamic Authorization Category",
            code="DYNA",
        )

        self.unit = UnitOfMeasurement.objects.create(
            name="Dynamic Authorization Unit",
            abbreviation="DYNA",
        )

        self.active_product = self.make_product(
            self.business,
            "Active Product",
        )

        self.inactive_product = self.make_product(
            self.business,
            "Inactive Product",
            active=False,
        )

        self.foreign_product = self.make_product(
            self.other,
            "Foreign Product",
        )

        self.unassigned_product = self.make_product(
            None,
            "Unassigned Product",
        )

        self.variant = self.make_variant(
            self.active_product,
            "DYNA-001",
        )

        self.inactive_variant = self.make_variant(
            self.active_product,
            "DYNA-002",
            active=False,
        )

        self.default_variant = self.make_variant(
            self.active_product,
            "DYNA-003",
            default=True,
        )

        self.foreign_variant = self.make_variant(
            self.foreign_product,
            "DYNA-004",
        )

        status = module_status(
            business_id=self.business.pk,
            key=CATALOG,
            branch_id=self.branch.pk,
            operator_id=self.staff.pk,
        )

        self.assertTrue(
            status.ready,
            f"Catalog setup incomplete: {status}",
        )

    def make_product(self, business, name, active=True):
        return Product.objects.create(
            business_entity=business,
            name=name,
            category=self.category,
            base_unit=self.unit,
            is_active=active,
        )

    def make_variant(
        self,
        product,
        sku,
        active=True,
        default=False,
    ):
        return ProductVariant.objects.create(
            product=product,
            name=sku,
            sku=sku,
            selling_price="100.00",
            is_active=active,
            is_default=default,
        )

    def grant_capability(self, key):
        return JobPositionCapability.objects.create(
            position=self.position,
            capability=self.capabilities[key],
            is_active=True,
        )

    def request(
        self,
        route,
        pk=None,
        data=None,
        actor=None,
        branch=None,
        method="POST",
    ):
        kwargs = {"pk": pk} if pk is not None else {}

        url = reverse(route, kwargs=kwargs)

        if method == "POST":
            request = self.factory.post(url, data or {})
        else:
            request = self.factory.get(url, data or {})

        request.user = actor or self.staff

        request.session = {
            "workspace_branch": (
                branch or self.branch
            ).pk,
        }

        request.resolver_match = resolve(url)

        return request

    def authorize(self, route, **kwargs):
        return resolve_dynamic_request_access(
            self.request(route, **kwargs)
        )

    def product_toggle(self, product, **kwargs):
        return self.authorize(
            "catalog:product_toggle",
            pk=product.pk,
            **kwargs,
        )

    def variant_toggle(self, variant, **kwargs):
        return self.authorize(
            "catalog:variant_toggle",
            pk=variant.pk,
            **kwargs,
        )

    def bulk(self, operation, products, **kwargs):
        return self.authorize(
            "catalog:product_bulk_status",
            data={
                "action": operation,
                "product_ids": [
                    str(product.pk)
                    for product in products
                ],
            },
            **kwargs,
        )

    def test_active_product_with_deactivate_grant(self):
        self.grant_capability("products.deactivate")

        self.assertTrue(
            self.product_toggle(self.active_product).granted
        )

    def test_activate_grant_cannot_deactivate(self):
        self.grant_capability("products.activate")

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_inactive_product_with_activate_grant(self):
        self.grant_capability("products.activate")

        self.assertTrue(
            self.product_toggle(self.inactive_product).granted
        )

    def test_deactivate_grant_cannot_activate(self):
        self.grant_capability("products.deactivate")

        self.assertFalse(
            self.product_toggle(self.inactive_product).granted
        )

    def test_product_without_action_grant_denied(self):
        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_product_without_page_grant_denied(self):
        self.grant_capability("products.deactivate")
        self.catalog_page_grant.delete()

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_foreign_product_denied(self):
        self.grant_capability("products.deactivate")

        self.assertFalse(
            self.product_toggle(self.foreign_product).granted
        )

    def test_unassigned_product_denied(self):
        self.grant_capability("products.deactivate")

        self.assertFalse(
            self.product_toggle(self.unassigned_product).granted
        )

    def test_nonexistent_product_denied(self):
        self.grant_capability("products.deactivate")

        self.assertFalse(
            self.authorize(
                "catalog:product_toggle",
                pk=999999999,
            ).granted
        )

    def test_forged_status_cannot_change_required_action(self):
        self.grant_capability("products.activate")

        self.assertFalse(
            self.product_toggle(
                self.active_product,
                data={
                    "is_active": "false",
                    "action": "activate",
                },
            ).granted
        )

    def test_active_variant_with_deactivate_grant(self):
        self.grant_capability("variants.deactivate")

        self.assertTrue(
            self.variant_toggle(self.variant).granted
        )

    def test_inactive_variant_with_activate_grant(self):
        self.grant_capability("variants.activate")

        self.assertTrue(
            self.variant_toggle(self.inactive_variant).granted
        )

    def test_variant_activate_grant_cannot_deactivate(self):
        self.grant_capability("variants.activate")

        self.assertFalse(
            self.variant_toggle(self.variant).granted
        )

    def test_foreign_variant_denied(self):
        self.grant_capability("variants.deactivate")

        self.assertFalse(
            self.variant_toggle(self.foreign_variant).granted
        )

    def test_default_variant_denied(self):
        self.grant_capability("variants.deactivate")

        self.assertFalse(
            self.variant_toggle(self.default_variant).granted
        )

    def test_valid_bulk_archive(self):
        self.grant_capability("products.bulk_deactivate")

        self.assertTrue(
            self.bulk(
                "archive",
                [self.active_product],
            ).granted
        )

    def test_valid_bulk_restore(self):
        self.grant_capability("products.bulk_activate")

        self.assertTrue(
            self.bulk(
                "restore",
                [self.inactive_product],
            ).granted
        )

    def test_single_action_does_not_grant_bulk_action(self):
        self.grant_capability("products.deactivate")

        self.assertFalse(
            self.bulk(
                "archive",
                [self.active_product],
            ).granted
        )

    def test_bulk_archive_does_not_grant_restore(self):
        self.grant_capability("products.bulk_deactivate")

        self.assertFalse(
            self.bulk(
                "restore",
                [self.inactive_product],
            ).granted
        )

    def test_mixed_business_bulk_selection_denied(self):
        self.grant_capability("products.bulk_deactivate")

        self.assertFalse(
            self.bulk(
                "archive",
                [
                    self.active_product,
                    self.foreign_product,
                ],
            ).granted
        )

    def test_bulk_missing_product_denied(self):
        self.grant_capability("products.bulk_deactivate")

        self.assertFalse(
            self.authorize(
                "catalog:product_bulk_status",
                data={
                    "action": "archive",
                    "product_ids": [
                        str(self.active_product.pk),
                        "999999999",
                    ],
                },
            ).granted
        )

    def test_individual_action_deny(self):
        self.grant_capability("products.deactivate")

        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.capabilities["products.deactivate"],
            decision="deny",
        )

        decision = self.product_toggle(self.active_product)

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "individual_action_deny",
        )

    def test_individual_action_allow(self):
        PersonnelCapabilityOverride.objects.create(
            membership=self.member,
            capability=self.capabilities["products.deactivate"],
            decision="allow",
        )

        self.assertTrue(
            self.product_toggle(self.active_product).granted
        )

    def test_individual_page_deny(self):
        self.grant_capability("products.deactivate")

        PersonnelPageOverride.objects.create(
            membership=self.member,
            page=self.catalog_page,
            decision="deny",
        )

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_suspended_catalog_denied(self):
        self.grant_capability("products.deactivate")

        self.subscription.suspended_modules.add(self.catalog)

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_paused_subscription_denied(self):
        self.grant_capability("products.deactivate")

        self.subscription.is_active = False
        self.subscription.save(update_fields=["is_active"])

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_inactive_capability_denied(self):
        self.grant_capability("products.deactivate")

        capability = self.capabilities["products.deactivate"]
        capability.is_active = False
        capability.save(update_fields=["is_active"])

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )

    def test_owner_cannot_target_other_business_workspace(self):
        self.assertFalse(
            self.product_toggle(
                self.foreign_product,
                actor=self.owner,
                branch=self.branch,
            ).granted
        )

    def test_platform_administrator_denied(self):
        self.assertFalse(
            self.product_toggle(
                self.active_product,
                actor=self.platform,
            ).granted
        )

    def test_unsynchronized_route_denied(self):
        self.grant_capability("products.deactivate")

        PageRoute.objects.filter(
            route_name="catalog:product_toggle",
        ).delete()

        decision = self.product_toggle(self.active_product)

        self.assertFalse(decision.granted)
        self.assertEqual(
            decision.reason,
            "unsynchronized_route",
        )

    def test_granted_decision_does_not_mutate_product(self):
        self.grant_capability("products.deactivate")

        self.assertTrue(
            self.product_toggle(self.active_product).granted
        )

        self.active_product.refresh_from_db()

        self.assertTrue(self.active_product.is_active)

    def test_granted_decision_does_not_mutate_variant(self):
        self.grant_capability("variants.deactivate")

        self.assertTrue(
            self.variant_toggle(self.variant).granted
        )

        self.variant.refresh_from_db()

        self.assertTrue(self.variant.is_active)

    def test_granted_bulk_decision_does_not_mutate_records(self):
        self.grant_capability("products.bulk_deactivate")

        self.assertTrue(
            self.bulk(
                "archive",
                [self.active_product],
            ).granted
        )

        self.active_product.refresh_from_db()
        self.assertTrue(self.active_product.is_active)

    def test_state_change_requires_new_authorization(self):
        self.grant_capability("products.deactivate")

        self.assertTrue(
            self.product_toggle(self.active_product).granted
        )

        self.active_product.is_active = False
        self.active_product.save(update_fields=["is_active"])

        self.assertFalse(
            self.product_toggle(self.active_product).granted
        )
