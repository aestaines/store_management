from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from apps.audit_logs.models import AuditLog
from apps.core.testing import RoleTestCase
from apps.stores.models import BusinessEntity, POSTerminal, Store, Warehouse
from apps.stores.selectors import get_active_store


class BusinessEntityModelTests(TestCase):
    def test_existing_store_can_remain_unassigned_during_migration(self):
        store = Store.objects.create(name="Legacy Store", code="LEGACY")
        self.assertIsNone(store.business_entity_id)

    def test_business_entity_can_own_multiple_stores(self):
        entity = BusinessEntity.objects.create(
            code="ABC",
            registered_name="ABC Retail Corporation",
            tin="12345678900000",
        )
        first = Store.objects.create(name="Head Office", code="HO", business_entity=entity)
        second = Store.objects.create(name="Branch 001", code="BR001", business_entity=entity)
        self.assertEqual(entity.stores.count(), 2)
        self.assertEqual(first.business_entity, second.business_entity)

    def test_branch_codes_are_unique_within_a_business_entity(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        Store.objects.create(name="Branch 1", code="B1", business_entity=entity, branch_code="00001")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Store.objects.create(name="Branch 2", code="B2", business_entity=entity, branch_code="00001")

    def test_business_entity_can_have_only_one_head_office(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        Store.objects.create(name="Head Office", code="HO", business_entity=entity, is_head_office=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Store.objects.create(name="Another Head Office", code="HO2", business_entity=entity, is_head_office=True)

    def test_head_office_slot_tracks_entity_assignment(self):
        first_entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        second_entity = BusinessEntity.objects.create(code="XYZ", registered_name="XYZ Trading")
        store = Store.objects.create(
            name="Head Office", code="HO", business_entity=first_entity, is_head_office=True
        )
        self.assertEqual(store.head_office_entity_id, first_entity.pk)

        store.business_entity = second_entity
        store.save(update_fields=["business_entity"])
        store.refresh_from_db()
        self.assertEqual(store.head_office_entity_id, second_entity.pk)

        store.is_head_office = False
        store.save(update_fields=["is_head_office"])
        store.refresh_from_db()
        self.assertIsNone(store.head_office_entity_id)

    def test_multiple_stores_can_leave_branch_code_unassigned(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        first = Store.objects.create(name="Store 1", code="S1", business_entity=entity)
        second = Store.objects.create(name="Store 2", code="S2", business_entity=entity)
        self.assertIsNone(first.branch_code)
        self.assertIsNone(second.branch_code)

    def test_non_head_office_stores_can_share_the_same_entity(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        first = Store.objects.create(name="Branch 1", code="B1", business_entity=entity)
        second = Store.objects.create(name="Branch 2", code="B2", business_entity=entity)
        self.assertIsNone(first.head_office_entity_id)
        self.assertIsNone(second.head_office_entity_id)

    def test_different_entities_can_reuse_branch_codes(self):
        first = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        second = BusinessEntity.objects.create(code="XYZ", registered_name="XYZ Trading")
        Store.objects.create(name="Branch 1", code="A1", business_entity=first, branch_code="00001")
        Store.objects.create(name="Branch 1", code="X1", business_entity=second, branch_code="00001")

    def test_business_entity_is_protected_while_stores_are_linked(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail Corporation")
        Store.objects.create(name="Head Office", code="HO", business_entity=entity)
        with self.assertRaises(ProtectedError):
            entity.delete()

    def test_verified_entity_is_reset_when_registered_identity_changes(self):
        entity = BusinessEntity.objects.create(
            code="ABC", registered_name="ABC Retail", tin="12345678900000",
            tax_registration_status="vat", registered_address="1 Main St",
            registration_verification_status="verified",
        )
        entity.registered_name = "ABC Retail Holdings"
        entity.save(update_fields=["registered_name"])
        entity.refresh_from_db()
        self.assertEqual(entity.registration_verification_status, "unverified")
        self.assertIsNone(entity.registration_verified_at)
        self.assertIsNone(entity.registration_verified_by)

    def test_taxpayer_identity_change_also_invalidates_verified_branches(self):
        entity = BusinessEntity.objects.create(
            code="ABC", registered_name="ABC Retail",
            registration_verification_status="verified",
        )
        branch = Store.objects.create(
            name="Branch", code="BR1", business_entity=entity,
            registration_verification_status="verified",
        )
        entity.registered_name = "ABC Retail Holdings"
        entity.save(update_fields=["registered_name"])
        branch.refresh_from_db()
        self.assertEqual(branch.registration_verification_status, "unverified")
        self.assertIsNone(branch.registration_verified_at)


class StoreModelTests(TestCase):
    def test_only_one_default_store(self):
        a = Store.objects.create(name="A", code="A", is_default=True)
        Store.objects.create(name="B", code="B", is_default=True)
        a.refresh_from_db()
        self.assertFalse(a.is_default)
        self.assertEqual(Store.objects.filter(is_default=True).count(), 1)

    def test_only_one_default_warehouse_per_store(self):
        s1 = Store.objects.create(name="A", code="A")
        s2 = Store.objects.create(name="B", code="B")
        w1 = Warehouse.objects.create(store=s1, name="Floor", code="A1", is_default=True)
        Warehouse.objects.create(store=s1, name="Back", code="A2", is_default=True)
        other = Warehouse.objects.create(store=s2, name="Floor", code="B1", is_default=True)
        w1.refresh_from_db()
        other.refresh_from_db()
        self.assertFalse(w1.is_default)
        self.assertTrue(other.is_default)

    def test_warehouse_name_unique_within_store(self):
        s = Store.objects.create(name="A", code="A")
        Warehouse.objects.create(store=s, name="Floor", code="A1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Warehouse.objects.create(store=s, name="Floor", code="A2")

    def test_store_with_warehouses_is_protected_from_deletion(self):
        s = Store.objects.create(name="A", code="A")
        Warehouse.objects.create(store=s, name="Floor", code="A1")
        with self.assertRaises(ProtectedError):
            s.delete()

    def test_seed_store_is_idempotent(self):
        call_command("seed_store", verbosity=0)
        call_command("seed_store", verbosity=0)
        self.assertEqual(Store.objects.count(), 1)
        self.assertEqual(Warehouse.objects.count(), 2)
        self.assertEqual(Warehouse.objects.filter(is_default=True).count(), 1)

    def test_active_store_selection(self):
        self.assertIsNone(get_active_store())
        default = Store.objects.create(name="Main", code="M", is_default=True)
        branch = Store.objects.create(name="Branch", code="B")
        self.assertEqual(get_active_store(), default)

        class FakeUser:
            store_id = branch.pk

        self.assertEqual(get_active_store(FakeUser()), branch)


STORE_DATA = {"name": "Corner Store", "code": "corner", "address": "1 Main St", "city": "Pasig",
              "phone": "02-1234", "email": "", "tin": "", "receipt_policy_enabled": "",
              "receipt_policy_text": "", "receipt_footer": "Salamat!",
              "currency_symbol": "₱", "vat_rate": "12", "loyalty_amount_per_point": "100",
              "prices_include_tax": "on", "is_default": "on", "is_active": "on"}


class SettingsViewTests(RoleTestCase):
    def test_business_entity_form_explains_and_requires_tax_registration_type(self):
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("stores:business_entity_create"))
        self.assertContains(response, "BIR tax registration type")
        self.assertContains(response, "VAT registered")
        self.assertContains(response, "Non-VAT registered")
        self.assertContains(response, "Select VAT / Non-VAT registration")

    def test_business_entity_form_rejects_unspecified_tax_registration_type(self):
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("stores:business_entity_create"), {
            "code": "abc", "registered_name": "ABC Retail Corporation",
            "business_name": "ABC Retail", "tin": "12345678900000",
            "tax_registration_status": "unspecified", "registered_address": "1 Main St",
            "registered_city": "Pasig", "registered_province": "Metro Manila",
            "registered_postal_code": "1600", "is_active": "on",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(BusinessEntity.objects.filter(code="ABC").exists())
        self.assertContains(response, "Select a valid choice")

    def test_store_form_explains_branch_verification_evidence(self):
        store = Store.objects.create(name="Main", code="FORM-MAIN")
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("stores:store_edit", args=[store.pk]))
        self.assertContains(response, "Supporting branch registration document reference")
        self.assertContains(response, "Required before branch verification")
        self.assertContains(response, "Registered branch city / municipality")

    def test_platform_creates_business_entity_and_it_is_audited(self):
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("stores:business_entity_create"), {
            "code": "abc", "registered_name": "ABC Retail Corporation",
            "business_name": "ABC Retail", "tin": "12345678900000",
            "tax_registration_status": "vat", "registered_address": "1 Main St",
            "registered_city": "Pasig", "registered_province": "Metro Manila",
            "registered_postal_code": "1600", "is_active": "on",
        })
        self.assertRedirects(response, reverse("stores:settings") + "?tab=business")
        entity = BusinessEntity.objects.get(code="ABC")
        self.assertTrue(AuditLog.objects.filter(module="stores", action="config", record_id=str(entity.pk)).exists())

    def test_store_can_be_assigned_to_business_entity_as_head_office(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        self.client.force_login(self.superuser)
        data = dict(STORE_DATA, business_entity=entity.pk, branch_code="00000", is_head_office="on",
                    province="Metro Manila", postal_code="1600")
        response = self.client.post(reverse("stores:store_create"), data)
        self.assertRedirects(response, reverse("stores:settings") + "?tab=branches")
        store = Store.objects.get(code="CORNER")
        self.assertEqual(store.business_entity, entity)
        self.assertTrue(store.is_head_office)
        self.assertEqual(store.branch_code, "00000")

    def test_head_office_requires_business_entity(self):
        self.client.force_login(self.superuser)
        data = dict(STORE_DATA, is_head_office="on")
        response = self.client.post(reverse("stores:store_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Store.objects.exists())

    def test_store_receipt_policy_requires_text_when_enabled(self):
        self.client.force_login(self.superuser)
        data = dict(STORE_DATA, receipt_policy_enabled="on", receipt_policy_text="   ")
        response = self.client.post(reverse("stores:store_create"), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Store.objects.exists())
        self.assertContains(response, "Enter the exchange / return policy")

    def test_platform_creates_store_and_it_is_audited(self):
        self.client.force_login(self.superuser)
        resp = self.client.post(reverse("stores:store_create"), STORE_DATA)
        self.assertRedirects(resp, reverse("stores:settings") + "?tab=branches")
        store = Store.objects.get(name="Corner Store")
        self.assertEqual(store.code, "CORNER")
        self.assertTrue(AuditLog.objects.filter(module="stores", action="config", record_id=str(store.pk)).exists())

    def test_edit_store_logs_only_changed_fields(self):
        store = Store.objects.create(name="Main", code="MAIN", phone="111", is_default=True)
        self.client.force_login(self.superuser)
        data = dict(STORE_DATA, name="Main", code="MAIN", phone="222")
        self.client.post(reverse("stores:store_edit", args=[store.pk]), data)
        store.refresh_from_db()
        self.assertEqual(store.phone, "222")
        entry = AuditLog.objects.filter(module="stores", record_id=str(store.pk)).latest("created_at")
        self.assertEqual(entry.old_values["phone"], "111")
        self.assertEqual(entry.new_values["phone"], "222")
        self.assertNotIn("name", entry.new_values)

    def test_warehouse_create_edit_and_toggle(self):
        store = Store.objects.create(name="Main", code="MAIN", is_default=True)
        self.client.force_login(self.superuser)
        data = {"store": store.pk, "name": "Back Room", "code": "back-1", "kind": "backroom", "is_active": "on"}
        self.client.post(reverse("stores:warehouse_create"), data)
        wh = Warehouse.objects.get(name="Back Room")
        self.assertEqual(wh.code, "BACK-1")
        self.client.post(reverse("stores:warehouse_toggle", args=[wh.pk]))
        wh.refresh_from_db()
        self.assertFalse(wh.is_active)

    def test_default_warehouse_cannot_be_deactivated(self):
        store = Store.objects.create(name="Main", code="MAIN")
        wh = Warehouse.objects.create(store=store, name="Floor", code="F", is_default=True)
        self.client.force_login(self.superuser)
        self.client.post(reverse("stores:warehouse_toggle", args=[wh.pk]))
        wh.refresh_from_db()
        self.assertTrue(wh.is_active)

    def test_duplicate_store_code_rejected(self):
        Store.objects.create(name="Main", code="CORNER")
        self.client.force_login(self.superuser)
        resp = self.client.post(reverse("stores:store_create"), STORE_DATA)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Store.objects.count(), 1)

    def test_non_owners_are_forbidden(self):
        for user in (self.manager, self.cashier, self.accountant):
            self.client.force_login(user)
            self.assertEqual(self.client.post(reverse("stores:store_create"), STORE_DATA).status_code, 403)
        self.assertEqual(Store.objects.count(), 0)

    def test_platform_can_verify_business_entity_and_action_is_audited(self):
        entity = BusinessEntity.objects.create(
            code="ABC", registered_name="ABC Retail Corporation", tin="12345678900000",
            tax_registration_status="vat", registered_address="1 Main St",
            registration_document_reference="COR-2026-001",
        )
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("stores:business_entity_verify", args=[entity.pk]))
        self.assertRedirects(response, reverse("stores:settings") + "?tab=business")
        entity.refresh_from_db()
        self.assertEqual(entity.registration_verification_status, "verified")
        self.assertEqual(entity.registration_verified_by, self.superuser)
        self.assertIsNotNone(entity.registration_verified_at)
        self.assertTrue(AuditLog.objects.filter(
            module="stores", record_id=str(entity.pk), message="Business entity registration identity verified"
        ).exists())

    def test_entity_verification_requires_identity_and_evidence_reference(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        self.client.force_login(self.superuser)
        self.client.post(reverse("stores:business_entity_verify", args=[entity.pk]))
        entity.refresh_from_db()
        self.assertEqual(entity.registration_verification_status, "unverified")

    def test_branch_verification_reports_each_missing_requirement(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        store = Store.objects.create(name="Main", code="MAIN", business_entity=entity)
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("stores:store_verify", args=[store.pk]), follow=True)
        self.assertContains(response, "Business Entity marked as Verified")
        self.assertContains(response, "registered branch address")
        self.assertContains(response, "registered branch city / municipality")
        self.assertContains(response, "registered branch province")
        self.assertContains(response, "supporting branch registration document reference")
        store.refresh_from_db()
        self.assertEqual(store.registration_verification_status, "unverified")

    def test_store_form_has_all_branch_verification_fields(self):
        store = Store.objects.create(name="Main", code="FORM-BRANCH")
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("stores:store_edit", args=[store.pk]))
        for label in (
            "Registered branch address",
            "Registered branch city / municipality",
            "Registered branch province",
            "Supporting branch registration document reference",
            "Branch verification notes",
        ):
            self.assertContains(response, label)

    def test_platform_can_verify_branch_and_identity_edit_invalidates_it(self):
        entity = BusinessEntity.objects.create(
            code="ABC", registered_name="ABC Retail",
            registration_verification_status="verified",
        )
        store = Store.objects.create(
            name="Main", code="MAIN", business_entity=entity, address="1 Main St",
            city="Pasig", province="Metro Manila",
            registration_document_reference="BRANCH-REG-001",
        )
        self.client.force_login(self.superuser)
        self.client.post(reverse("stores:store_verify", args=[store.pk]))
        store.refresh_from_db()
        self.assertEqual(store.registration_verification_status, "verified")
        store.address = "2 Main St"
        store.save(update_fields=["address"])
        store.refresh_from_db()
        self.assertEqual(store.registration_verification_status, "unverified")

    def test_cashier_cannot_verify_business_entity(self):
        entity = BusinessEntity.objects.create(
            code="ABC", registered_name="ABC Retail", tin="12345678900000",
            tax_registration_status="vat", registered_address="1 Main St",
            registration_document_reference="COR-001",
        )
        self.client.force_login(self.cashier)
        response = self.client.post(reverse("stores:business_entity_verify", args=[entity.pk]))
        self.assertEqual(response.status_code, 403)
        entity.refresh_from_db()
        self.assertEqual(entity.registration_verification_status, "unverified")

    def test_topbar_shows_active_store(self):
        Store.objects.create(name="Mang Tomas Grocery", code="MT", is_default=True)
        self.client.force_login(self.cashier)
        self.assertContains(self.client.get(reverse("dashboard:index")), "Mang Tomas Grocery")


class POSTerminalModelTests(TestCase):
    def setUp(self):
        self.store = Store.objects.create(name="Main", code="MAIN")

    def test_terminal_belongs_to_a_store(self):
        terminal = POSTerminal.objects.create(store=self.store, code="POS01", name="Front Counter")
        self.assertEqual(self.store.terminals.get(), terminal)

    def test_terminal_code_is_unique_within_store(self):
        POSTerminal.objects.create(store=self.store, code="POS01", name="Front Counter")
        with self.assertRaises(IntegrityError), transaction.atomic():
            POSTerminal.objects.create(store=self.store, code="POS01", name="Second Counter")

    def test_different_stores_can_reuse_terminal_code(self):
        other_store = Store.objects.create(name="Branch", code="BRANCH")
        POSTerminal.objects.create(store=self.store, code="POS01", name="Front Counter")
        other = POSTerminal.objects.create(store=other_store, code="POS01", name="Front Counter")
        self.assertEqual(other.code, "POS01")

    def test_only_one_default_terminal_per_store(self):
        first = POSTerminal.objects.create(store=self.store, code="POS01", name="Front", is_default=True)
        second = POSTerminal.objects.create(store=self.store, code="POS02", name="Back", is_default=True)
        first.refresh_from_db()
        self.assertFalse(first.is_default)
        self.assertTrue(second.is_default)

    def test_each_store_can_have_its_own_default_terminal(self):
        other_store = Store.objects.create(name="Branch", code="BRANCH")
        first = POSTerminal.objects.create(store=self.store, code="POS01", name="Front", is_default=True)
        second = POSTerminal.objects.create(store=other_store, code="POS01", name="Front", is_default=True)
        self.assertTrue(first.is_default)
        self.assertTrue(second.is_default)

    def test_store_with_terminals_is_protected_from_deletion(self):
        POSTerminal.objects.create(store=self.store, code="POS01", name="Front")
        with self.assertRaises(ProtectedError):
            self.store.delete()

    def test_verified_branch_is_reset_when_registered_identity_changes(self):
        entity = BusinessEntity.objects.create(code="ABC", registered_name="ABC Retail")
        store = Store.objects.create(
            name="Main", code="BR-VERIFY", business_entity=entity, address="1 Main St",
            city="Pasig", province="Metro Manila",
            registration_verification_status="verified",
        )
        store.address = "2 Main St"
        store.save(update_fields=["address"])
        store.refresh_from_db()
        self.assertEqual(store.registration_verification_status, "unverified")


class POSTerminalSettingsViewTests(RoleTestCase):
    def test_platform_creates_terminal_and_it_is_audited(self):
        store = Store.objects.create(name="Main", code="MAIN")
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("stores:pos_terminal_create"), {
            "store": store.pk, "code": "pos01", "name": "Front Counter",
            "machine_identification_number": "MIN-123",
            "machine_serial_number": "SERIAL-123",
            "software_license_number": "LIC-123",
            "is_default": "on", "is_active": "on",
        })
        self.assertRedirects(response, reverse("stores:settings") + "?tab=terminals")
        terminal = POSTerminal.objects.get(store=store, code="POS01")
        self.assertEqual(terminal.machine_identification_number, "MIN-123")
        self.assertTrue(terminal.is_default)
        self.assertTrue(AuditLog.objects.filter(
            module="stores", action="config", record_id=str(terminal.pk)
        ).exists())

    def test_terminal_edit_is_audited(self):
        store = Store.objects.create(name="Main", code="MAIN")
        terminal = POSTerminal.objects.create(store=store, code="POS01", name="Front")
        self.client.force_login(self.superuser)
        response = self.client.post(reverse("stores:pos_terminal_edit", args=[terminal.pk]), {
            "store": store.pk, "code": "POS01", "name": "Front Counter",
            "machine_identification_number": "", "machine_serial_number": "",
            "software_license_number": "", "is_active": "on",
        })
        self.assertRedirects(response, reverse("stores:settings") + "?tab=terminals")
        terminal.refresh_from_db()
        self.assertEqual(terminal.name, "Front Counter")
        self.assertTrue(AuditLog.objects.filter(
            module="stores", action="config", record_id=str(terminal.pk)
        ).exists())

    def test_terminal_management_requires_settings_permission(self):
        store = Store.objects.create(name="Main", code="MAIN")
        self.client.force_login(self.cashier)
        response = self.client.post(reverse("stores:pos_terminal_create"), {
            "store": store.pk, "code": "POS01", "name": "Front Counter",
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(POSTerminal.objects.exists())
