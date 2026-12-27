from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.inventory.models import StockCount, StockLevel, StockTransfer
from apps.organization.models import JobPositionCapability, JobPositionPageAccess
from apps.stores.business_workspace_session import KEY
from . import test_inventory_overview_pilot as fixtures
from .models import CapabilityAction, ModuleResource, PageRoute, RegisteredPage, ResourceCapability
from .store_inventory import EXPORT, ROUTES, operation


@override_settings(ERP_STORE_INVENTORY_ENABLED=True, ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True,
                   ERP_BUSINESS_WORKSPACE_ENABLED=True, OTP_LOGIN_INTEGRATION_ENABLED=False)
class StoreInventoryTests(TestCase):
    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.InventoryOverviewPilotTests.setUp(self)
        self.pages, self.caps = {}, {}
        for route in sorted(ROUTES):
            definition, contracts = operation(route, "GET")
            page, _ = RegisteredPage.objects.update_or_create(
                key=definition.key, defaults={"module": self.module, "label": definition.label, "is_active": True})
            for name in definition.routes:
                PageRoute.objects.update_or_create(route_name=name, slug="", defaults={"page": page})
            self.pages[route] = page
            contract = contracts[-1]
            resource, _ = ModuleResource.objects.get_or_create(
                module=self.module, code=contract.resource, defaults={"name": contract.resource})
            action, _ = CapabilityAction.objects.get_or_create(
                code=contract.action, defaults={"name": contract.action})
            self.caps[route], _ = ResourceCapability.objects.update_or_create(
                resource=resource, action=action, defaults={"is_active": True})
        counts = self.caps["inventory:count_list"].resource
        for code in ("update", "apply", "cancel"):
            action, _ = CapabilityAction.objects.get_or_create(code=code, defaults={"name": code})
            self.caps[code], _ = ResourceCapability.objects.update_or_create(
                resource=counts, action=action, defaults={"is_active": True})
            self.pages[code] = self.pages["inventory:count_list"]
        self.client.force_login(self.staff)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(self.switch, {"branch": self.branch.pk})
        self.home = reverse("stores:store_management")

    def grant_tool(self, route):
        JobPositionPageAccess.objects.update_or_create(
            position=self.position, page=self.pages[route], defaults={"is_allowed": True})
        return JobPositionCapability.objects.create(position=self.position, capability=self.caps[route])

    def test_tools_are_independent_of_overview_and_require_both_grants(self):
        self.page_grant.delete()
        route = "inventory:movement_list"
        url = reverse(route)
        self.assertEqual(self.client.get(url).status_code, 403)
        grant = self.grant_tool(route)
        self.assertContains(self.client.get(self.home), url)
        response = self.client.get(url)
        self.assertContains(response, "Stock movements")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(url, {"warehouse": self.sibling_warehouse.pk}).status_code, 403)
        self.assertEqual(self.client.post(url).status_code, 403)
        grant.delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.grant_tool(route)
        JobPositionPageAccess.objects.filter(position=self.position, page=self.pages[route]).delete()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_branch_lists_cannot_start_or_apply_transactions(self):
        StockCount.objects.create(warehouse=self.warehouse, number="LOCAL-COUNT")
        StockCount.objects.create(warehouse=self.sibling_warehouse, number="SIBLING-COUNT")
        StockTransfer.objects.create(from_warehouse=self.warehouse, to_warehouse=self.sibling_warehouse,
                                     number="LOCAL-TRANSFER")
        for route, label in (("inventory:count_list", "LOCAL-COUNT"), ("inventory:transfer_list", "LOCAL-TRANSFER")):
            self.grant_tool(route)
            response = self.client.get(reverse(route))
            self.assertContains(response, label)
            self.assertNotContains(response, "SIBLING-COUNT")
            self.assertEqual(len(response.context["actions"]), 1)
            self.assertFalse(response.context["create_url"])
        for route in ("inventory:count_create", "inventory:transfer_create"):
            self.assertEqual(self.client.post(reverse(route)).status_code, 403)

    def test_expiry_export_requires_view_and_export(self):
        url = reverse("inventory:expiry")
        export = reverse(EXPORT)
        view = self.grant_tool("inventory:expiry")
        from apps.catalog.models import Category
        local = Category.objects.create(name="Expiry local", code="EXP1", business_entity=self.business)
        foreign = Category.objects.create(name="Expiry foreign", code="EXP1", business_entity=self.other)
        self.assertContains(self.client.get(url, {"category": local.pk}), local.name)
        self.assertEqual(self.client.get(url, {"category": foreign.pk}).status_code, 403)
        self.assertNotContains(self.client.get(url), export)
        self.assertEqual(self.client.get(export).status_code, 403)
        self.grant_tool(EXPORT)
        self.assertContains(self.client.get(url), export)
        self.assertEqual(self.client.get(export, {"format": "csv"}).status_code, 200)
        view.delete()
        self.assertEqual(self.client.get(export).status_code, 403)

    def test_adjustment_rechecks_scope_and_revocation(self):
        route = "inventory:adjust"
        url = reverse(route)
        grant = self.grant_tool(route)
        response = self.client.get(url)
        self.assertContains(response, "workspace_revision")
        self.assertNotContains(response, self.sibling_warehouse.name)
        self.assertNotContains(response, "Pilot foreign product")
        data = {"store": self.branch.pk, "warehouse": self.warehouse.pk, "variant": self.variant.pk,
                "action": "add", "quantity": "2", "note": "Count correction",
                "workspace_revision": self.client.session[KEY]["revision"]}
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="old")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, warehouse=self.sibling_warehouse.pk)).status_code, 200)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        grant.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)
        levels = StockLevel.objects.filter(variant=self.variant)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 5)
        self.assertEqual(levels.get(warehouse=self.sibling_warehouse).quantity, 91)

    @override_settings(DEBUG=True, APP_ENV="test")
    def test_setup_does_not_grant_staff_access(self):
        route = "inventory:movement_list"
        cap = self.caps[route]
        ResourceCapability.objects.filter(pk=cap.pk).update(is_active=False)
        RegisteredPage.objects.filter(pk=self.pages[route].pk).update(is_active=False)
        call_command("prepare_store_inventory", stdout=StringIO())
        cap.refresh_from_db()
        self.assertFalse(cap.is_active)
        if str(connection.settings_dict.get("HOST") or "").lower() in {"", "localhost", "127.0.0.1", "::1"}:
            call_command("prepare_store_inventory", apply=True, stdout=StringIO())
            cap.refresh_from_db()
            self.assertTrue(cap.is_active)
            self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.grant_tool(route)
        ResourceCapability.objects.filter(pk=cap.pk).update(is_active=False)
        with self.assertRaises(CommandError):
            call_command("prepare_store_inventory", stdout=StringIO())

    def test_transfer_requires_source_workspace_and_independent_create_grant(self):
        self.grant_tool("inventory:transfer_list")
        url = reverse("inventory:transfer_create")
        data = {"from_store": self.branch.pk, "from_warehouse": self.warehouse.pk,
                "to_store": self.sibling.pk, "to_warehouse": self.sibling_warehouse.pk,
                "variant": self.variant.pk, "quantity": "1", "workspace_revision": self.client.session[KEY]["revision"]}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        create = self.grant_tool("inventory:transfer_create")
        response = self.client.get(url)
        self.assertContains(response, self.variant.sku)
        self.assertNotContains(response, "PIL-FOREIGN")
        self.assertContains(self.client.get(reverse("inventory:transfer_list")), url)
        self.assertEqual(self.client.post(url, dict(data, from_store=self.sibling.pk)).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, workspace_revision="stale")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(data, quantity="NaN")).status_code, 200)
        self.assertFalse(StockTransfer.objects.exists())
        response = self.client.post(url, data)
        transfer = StockTransfer.objects.get()
        self.assertRedirects(response, reverse("inventory:transfer_detail", args=[transfer.pk]))
        create.delete()
        self.assertEqual(self.client.post(url, data).status_code, 403)
        levels = StockLevel.objects.filter(variant=self.variant)
        self.assertEqual(levels.get(warehouse=self.warehouse).quantity, 2)
        self.assertEqual(levels.get(warehouse=self.sibling_warehouse).quantity, 92)

    def test_count_entry_and_application_are_independent(self):
        self.grant_tool("inventory:count_list")
        revision = self.client.session[KEY]["revision"]
        create = reverse("inventory:count_create")
        data = {"store": self.branch.pk, "warehouse": self.warehouse.pk, "workspace_revision": revision}
        self.assertEqual(self.client.post(create, data).status_code, 403)
        self.grant_tool("inventory:count_create")
        self.assertEqual(self.client.post(create, dict(data, warehouse=self.sibling_warehouse.pk)).status_code, 200)
        response = self.client.post(create, data)
        count = StockCount.objects.get()
        url = reverse("inventory:count_detail", args=[count.pk])
        self.assertRedirects(response, url)
        line = count.items.get()
        values = {"workspace_revision": revision, f"counted_{line.pk}": "6"}
        self.assertNotContains(self.client.get(url), "Save counts")
        self.assertEqual(self.client.post(url, dict(values, action="save")).status_code, 403)
        self.grant_tool("update")
        self.assertContains(self.client.get(url), "Save counts")
        self.assertEqual(self.client.post(url, dict(values, action="save")).status_code, 302)
        line.refresh_from_db()
        self.assertEqual(line.counted_quantity, 6)
        self.assertEqual(self.client.post(url, dict(values, action="apply")).status_code, 403)
        self.assertEqual(self.client.post(url, dict(values, action="cancel")).status_code, 403)
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)
        self.grant_tool("apply")
        self.assertEqual(self.client.post(url, dict(values, action=["save", "apply"])).status_code, 403)
        self.assertEqual(self.client.post(url, dict(values, action="apply")).status_code, 302)
        count.refresh_from_db()
        self.assertEqual(count.status, "applied")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 6)

    def test_cancel_is_branch_scoped_and_cannot_change_quantities(self):
        self.grant_tool("inventory:count_list")
        self.grant_tool("cancel")
        data = {"action": "cancel", "workspace_revision": self.client.session[KEY]["revision"]}
        other = StockCount.objects.create(warehouse=self.sibling_warehouse, number="CNT-OTHER")
        local = StockCount.objects.create(warehouse=self.warehouse, number="CNT-LOCAL")
        self.assertEqual(self.client.post(reverse("inventory:count_detail", args=[other.pk]), data).status_code, 404)
        url = reverse("inventory:count_detail", args=[local.pk])
        response = self.client.get(url)
        self.assertContains(response, "Cancel count")
        self.assertNotContains(response, "Save counts")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        local.refresh_from_db()
        self.assertEqual(local.status, "cancelled")
        self.assertEqual(StockLevel.objects.get(warehouse=self.warehouse, variant=self.variant).quantity, 3)
