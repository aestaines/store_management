from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.business_access import (
    create_business_entity, add_business_administrator,
    deactivate_business_membership, transfer_business_ownership,
)
from apps.accounts.business_permission_service import (
    has_business_permission, replace_business_permissions,
)


class DelegatedPermissionTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.owner = User.objects.create_user(username="grantowner", email="grantowner@example.com")
        self.delegate = User.objects.create_user(username="grantdelegate", email="grantdelegate@example.com")
        self.a = create_business_entity(owner=self.owner, code="GRANTA", registered_name="Grant A")
        self.b = create_business_entity(owner=self.owner, code="GRANTB", registered_name="Grant B")
        self.ma = add_business_administrator(actor=self.owner, business_entity=self.a, user=self.delegate)
        self.mb = add_business_administrator(actor=self.owner, business_entity=self.b, user=self.delegate)

    def grant(self, codes, actor=None, entity=None, membership=None):
        return replace_business_permissions(actor=actor or self.owner,
            business_entity=entity or self.a, membership_id=(membership or self.ma).pk,
            codes=codes)

    def test_independent_grants_and_default_denial(self):
        self.assertFalse(has_business_permission(self.delegate, self.a, "reports.view"))
        self.grant(["reports.view", "reports.view"])
        self.assertEqual(self.ma.permission_grants.count(), 1)
        self.assertTrue(has_business_permission(self.delegate, self.a, "reports.view"))
        self.assertFalse(has_business_permission(self.delegate, self.b, "reports.view"))
        self.grant(["inventory.view"], entity=self.b, membership=self.mb)
        self.grant([])
        self.assertFalse(has_business_permission(self.delegate, self.a, "reports.view"))
        self.assertTrue(has_business_permission(self.delegate, self.b, "inventory.view"))

    def test_invalid_and_unauthorized_replacements(self):
        self.grant(["reports.view"])
        with self.assertRaises(PermissionDenied):
            self.grant(["inventory.adjust"], actor=self.delegate)
        with self.assertRaises(ValidationError):
            self.grant(["ownership.transfer"])
        with self.assertRaises(ValidationError):
            self.grant(["reports.view"], membership=self.mb)
        self.assertTrue(has_business_permission(self.delegate, self.a, "reports.view"))
        self.assertFalse(has_business_permission(self.owner, self.a, "ownership.transfer"))

    def test_removal_and_reappointment_do_not_restore_grants(self):
        self.grant(["reports.view"])
        deactivate_business_membership(actor=self.owner, business_entity=self.a, user=self.delegate)
        self.assertFalse(self.ma.permission_grants.exists())
        add_business_administrator(actor=self.owner, business_entity=self.a, user=self.delegate)
        self.assertFalse(has_business_permission(self.delegate, self.a, "reports.view"))

    def test_ownership_transfer_clears_historical_grants(self):
        self.grant(["reports.view"])
        transfer_business_ownership(actor=self.owner, business_entity=self.a, new_owner=self.delegate)
        self.assertFalse(self.ma.permission_grants.exists())
        self.assertFalse(has_business_permission(self.owner, self.a, "reports.view"))
        self.assertTrue(has_business_permission(self.delegate, self.a, "reports.view"))

    def test_permission_changes_are_audited_and_noop_is_not(self):
        from apps.audit_logs.models import AuditLog
        self.grant(["reports.view"])
        entries = AuditLog.objects.filter(
            user=self.owner, action=AuditLog.Action.PERMISSION_CHANGE,
            message="Delegated business permissions replaced.",
        )
        self.assertEqual(entries.count(), 1)
        entry = entries.get()
        self.assertEqual(entry.old_values["permissions"], [])
        self.assertEqual(entry.new_values["permissions"], ["reports.view"])
        self.assertEqual(entry.new_values["business_entity_id"], self.a.pk)
        self.grant(["reports.view"])
        self.assertEqual(entries.count(), 1)
        self.grant([])
        self.assertEqual(entries.count(), 2)
        self.assertEqual(entries.first().new_values["permissions"], [])

    def test_inactive_user_and_business_are_denied(self):
        self.grant(["reports.view"])
        self.delegate.is_active = False
        self.delegate.save(update_fields=["is_active"])
        self.assertFalse(has_business_permission(self.delegate, self.a, "reports.view"))
        with self.assertRaises(ValidationError):
            self.grant(["reports.export"])
        self.delegate.is_active = True
        self.delegate.save(update_fields=["is_active"])
        self.a.is_active = False
        self.a.save(update_fields=["is_active"])
        self.assertFalse(has_business_permission(self.delegate, self.a, "reports.view"))
        with self.assertRaises(PermissionDenied):
            self.grant([])

    def test_automatic_cleanup_audit(self):
        from apps.audit_logs.models import AuditLog
        self.grant(["reports.view"])
        deactivate_business_membership(actor=self.owner, business_entity=self.a, user=self.delegate)
        entry = AuditLog.objects.get(message="Delegated permissions cleared on administrator removal.")
        self.assertEqual(entry.old_values["permissions"], ["reports.view"])
        self.assertEqual(entry.new_values["permissions"], [])
        self.assertEqual(entry.new_values["business_entity_id"], self.a.pk)
        add_business_administrator(actor=self.owner, business_entity=self.a, user=self.delegate)
        self.grant(["reports.export"])
        transfer_business_ownership(actor=self.owner, business_entity=self.a, new_owner=self.delegate)
        entry = AuditLog.objects.get(message="Delegated permissions cleared on ownership transfer.")
        self.assertEqual(entry.old_values["permissions"], ["reports.export"])
        self.assertEqual(entry.new_values["permissions"], [])
