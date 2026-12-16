from io import StringIO
from django.core.management import call_command
from django.test import TestCase
from apps.stores.models import BusinessEntity, Store


class TenantReadinessTests(TestCase):
    def test_reports_unclaimed_business_and_unregistered_branch_without_mutation(self):
        entity = BusinessEntity.objects.create(code="READY", registered_name="Readiness")
        branch = Store.objects.create(code="READY-B", name="Legacy branch")
        output = StringIO()
        call_command("check_tenant_readiness", stdout=output)
        self.assertIn("Active businesses without primary owner: 1", output.getvalue())
        self.assertIn("Active branches without business: 1", output.getvalue())
        entity.refresh_from_db()
        branch.refresh_from_db()
        self.assertIsNone(entity.primary_owner_id)
        self.assertIsNone(branch.business_entity_id)
