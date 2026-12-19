import json
from io import StringIO

from django.core.management import call_command, CommandError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.accounts.business_access import (
    business_administration_role, business_entities_for_user,
    can_administer_business_entity, create_business_entity,
)
from apps.accounts.models import BusinessEntityStaffMembership, User, UserStoreAssignment
from apps.inventory.models import StockTransfer
from apps.organization.models import JobPosition, PersonnelPositionAssignment
from apps.stores.models import BusinessEntity, Store, Warehouse


class FoundationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.a = create_business_entity(owner=self.owner, code="A", registered_name="Alpha")
        self.b = create_business_entity(owner=self.other, code="B", registered_name="Beta")

    def report(self, *args):
        output = StringIO()
        call_command("audit_erp_foundation", *args, stdout=output)
        return json.loads(output.getvalue())

    def test_valid_without_staff_or_branches_and_read_only(self):
        with CaptureQueriesContext(connection) as statements:
            report = self.report("--strict")
        self.assertEqual(report["inventory"]["businesses"], 2)
        self.assertFalse(any(report["findings"].values()))
        for query in statements:
            self.assertTrue(query["sql"].lstrip().upper().startswith("SELECT"), query["sql"])

    def test_stale_owner_row_grants_nothing_even_with_cached_entity(self):
        BusinessEntity.objects.filter(pk=self.a.pk).update(primary_owner=self.other)
        self.assertFalse(can_administer_business_entity(self.owner, self.a))
        self.assertIsNone(business_administration_role(self.owner, self.a.pk))
        self.assertFalse(business_entities_for_user(self.owner).exists())
        self.assertFalse(can_administer_business_entity(self.other, self.a))
        self.assertTrue(can_administer_business_entity(self.other, self.b))
        findings = self.report()["findings"]
        self.assertEqual(findings["stale_owner_memberships"], 1)
        self.assertEqual(findings["active_businesses_without_valid_owner"], 1)
        with self.assertRaises(CommandError):
            self.report("--strict")

    def test_unclaimed_business_cannot_use_orphaned_owner_row(self):
        BusinessEntity.objects.filter(pk=self.a.pk).update(primary_owner=None)
        self.assertFalse(can_administer_business_entity(self.owner, self.a))
        self.assertEqual(self.report()["findings"]["stale_owner_memberships"], 1)

    def test_deactivation_is_checked_even_with_cached_owner(self):
        User.objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assertFalse(can_administer_business_entity(self.owner, self.a))
        self.assertFalse(business_entities_for_user(self.owner).exists())
        self.assertEqual(self.report()["findings"]["active_businesses_without_valid_owner"], 1)

    def test_cached_platform_flag_does_not_survive_revocation(self):
        platform = User.objects.create_superuser(
            username="platform", email="platform@example.test", password="test-only",
        )
        self.assertTrue(can_administer_business_entity(platform, self.a))
        User.objects.filter(pk=platform.pk).update(is_superuser=False)
        self.assertFalse(business_entities_for_user(platform).exists())
        self.assertFalse(can_administer_business_entity(platform, self.a))

    def test_primary_assignment_and_foreign_position(self):
        branch = Store.objects.create(code="A1", name="Main", business_entity=self.a)
        user = User.objects.create_user(username="staff", email="staff@example.test", store=branch)
        staff = BusinessEntityStaffMembership.objects.create(
            business_entity=self.a, user=user, created_by=self.owner,
            role="Cashier", restricted_login=True,
        )
        findings = self.report()["findings"]
        self.assertEqual(findings["active_users_with_invalid_selected_branch"], 1)
        self.assertEqual(findings["restricted_staff_without_valid_primary"], 1)
        UserStoreAssignment.objects.create(user=user, store=branch)
        self.report("--strict")
        foreign = JobPosition.objects.create(business_entity=self.b, code="POS", title="Cashier")
        PersonnelPositionAssignment.objects.create(membership=staff, position=foreign)
        self.assertEqual(self.report()["findings"]["foreign_positions"], 1)

    def test_transfer_between_businesses_and_unclaimed_branch(self):
        def location(entity, code):
            store = Store.objects.create(name=code, code=code, business_entity=entity)
            return Warehouse.objects.create(name=code, code=code, store=store)

        origin = location(self.a, "A1")
        StockTransfer.objects.create(from_warehouse=origin, to_warehouse=location(self.a, "A2"))
        StockTransfer.objects.create(from_warehouse=origin, to_warehouse=location(self.b, "B1"))
        location(None, "OLD")
        findings = self.report()["findings"]
        self.assertEqual(findings["cross_business_transfers"], 1)
        self.assertEqual(findings["branches_without_business"], 1)
