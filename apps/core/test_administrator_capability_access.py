from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.core import test_administrator_capability_storage as fixtures
from apps.core.administrator_capability_access import (
    editable_administrator_capabilities,
    replace_administrator_capabilities,
)
from apps.core.models import AdministratorCapabilityGrant


SERVICE = "apps.core.administrator_capability_access"


class AdministratorCapabilityAccessTests(TestCase):

    MODULE = "aes.retail.inventory"

    def setUp(self):
        fixtures.AdministratorCapabilityStorageTests.setUp(self)

        self.eligible = {
            self.capability.pk,
            self.adjust.pk,
        }

        self.eligibility_patch = patch(
            f"{SERVICE}.editable_capabilities",
            side_effect=lambda business_id: set(self.eligible),
        )
        self.eligibility_patch.start()
        self.addCleanup(self.eligibility_patch.stop)

        self.policy_patch = patch(
            f"{SERVICE}.is_delegable_action",
            return_value=True,
        )
        self.policy = self.policy_patch.start()
        self.addCleanup(self.policy_patch.stop)

        self.audit_patch = patch(
            f"{SERVICE}.record",
        )
        self.audit = self.audit_patch.start()
        self.addCleanup(self.audit_patch.stop)

    def replace(self, **kwargs):
        values = {
            "actor": self.owner,
            "business_id": self.business.pk,
            "membership_id": self.membership.pk,
            "capability_ids": {self.capability.pk},
            "expected_selected": set(),
            "expected_editable": set(self.eligible),
        }
        values.update(kwargs)
        return replace_administrator_capabilities(**values)

    def grant_ids(self, membership=None):
        member = membership or self.membership

        return set(
            member.capability_grants.values_list(
                "capability_id",
                flat=True,
            )
        )

    def create_grant(self, capability=None, membership=None):
        return AdministratorCapabilityGrant.objects.create(
            membership=membership or self.membership,
            capability=capability or self.capability,
        )

    def test_editable_capabilities(self):
        self.assertEqual(
            editable_administrator_capabilities(
                self.business.pk,
            ),
            self.eligible,
        )

    def test_empty_delegation_policy(self):
        self.policy.return_value = False

        self.assertEqual(
            editable_administrator_capabilities(
                self.business.pk,
            ),
            set(),
        )

    def test_owner_can_grant(self):
        self.replace()

        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )

    def test_owner_can_grant_multiple_capabilities(self):
        self.replace(
            capability_ids=self.eligible,
        )

        self.assertEqual(
            self.grant_ids(),
            self.eligible,
        )

    def test_owner_can_revoke(self):
        self.create_grant()

        self.replace(
            capability_ids=set(),
            expected_selected={self.capability.pk},
        )

        self.assertEqual(self.grant_ids(), set())

    def test_owner_can_replace_grants(self):
        self.create_grant()

        self.replace(
            capability_ids={self.adjust.pk},
            expected_selected={self.capability.pk},
        )

        self.assertEqual(
            self.grant_ids(),
            {self.adjust.pk},
        )

    def test_anonymous_actor_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(actor=AnonymousUser())

    def test_platform_administrator_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(actor=self.platform)

    def test_regular_personnel_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(actor=self.staff)

    def test_administrator_self_grant_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(actor=self.delegate)

    def test_inactive_owner_denied(self):
        type(self.owner).objects.filter(
            pk=self.owner.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace()

    def test_inactive_administrator_membership_denied(self):
        self.membership.is_active = False
        self.membership.save()

        with self.assertRaises(PermissionDenied):
            self.replace()

    def test_inactive_administrator_account_denied(self):
        type(self.delegate).objects.filter(
            pk=self.delegate.pk,
        ).update(is_active=False)

        with self.assertRaises(PermissionDenied):
            self.replace()

    def test_staff_administrator_account_denied(self):
        type(self.delegate).objects.filter(
            pk=self.delegate.pk,
        ).update(is_staff=True)

        with self.assertRaises(PermissionDenied):
            self.replace()

    def test_foreign_membership_denied(self):
        with self.assertRaises(PermissionDenied):
            self.replace(
                membership_id=self.other_membership.pk,
            )

    def test_other_business_grants_preserved(self):
        self.create_grant(
            membership=self.other_membership,
            capability=self.adjust,
        )

        self.replace()

        self.assertEqual(
            self.grant_ids(self.other_membership),
            {self.adjust.pk},
        )

    def test_unavailable_capability_denied(self):
        self.eligible.remove(self.adjust.pk)

        with self.assertRaises(PermissionDenied):
            self.replace(
                capability_ids={self.adjust.pk},
            )

    def test_non_delegable_capability_denied(self):
        self.policy.return_value = False

        with self.assertRaises(PermissionDenied):
            self.replace()

    def test_unavailable_existing_grant_preserved(self):
        self.create_grant(capability=self.adjust)
        self.eligible.remove(self.adjust.pk)

        self.replace()

        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk, self.adjust.pk},
        )

    def test_stale_selected_grants_rejected(self):
        self.create_grant()

        with self.assertRaises(ValidationError):
            self.replace(
                expected_selected=set(),
            )

    def test_stale_editable_capabilities_rejected(self):
        with self.assertRaises(ValidationError):
            self.replace(
                expected_editable={self.capability.pk},
            )

    def test_invalid_capability_identifiers_rejected(self):
        invalid = [
            None,
            "1",
            {True},
            {0},
            {-1},
            {1.5},
            {"1"},
        ]

        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    self.replace(capability_ids=value)

    def test_invalid_snapshot_rejected(self):
        with self.assertRaises(ValidationError):
            self.replace(expected_selected=None)

    def test_noop_does_not_record_audit(self):
        self.create_grant()

        self.replace(
            expected_selected={self.capability.pk},
        )

        self.audit.assert_not_called()

    def test_grant_records_audit(self):
        self.replace()

        self.audit.assert_called_once()

        values = self.audit.call_args.kwargs

        self.assertEqual(values["user"], self.owner)
        self.assertEqual(values["instance"], self.membership)
        self.assertEqual(
            values["old"],
            {"capability_ids": []},
        )
        self.assertEqual(
            values["new"],
            {
                "business_entity_id": self.business.pk,
                "capability_ids": [self.capability.pk],
            },
        )

    def test_denied_request_does_not_record_audit(self):
        with self.assertRaises(PermissionDenied):
            self.replace(actor=self.delegate)

        self.audit.assert_not_called()
        self.assertEqual(self.grant_ids(), set())

    def test_audit_failure_rolls_back_new_grant(self):
        self.audit.side_effect = RuntimeError(
            "Simulated audit failure"
        )

        with self.assertRaises(RuntimeError):
            self.replace()

        self.assertEqual(self.grant_ids(), set())

    def test_audit_failure_rolls_back_revocation(self):
        self.create_grant()

        self.audit.side_effect = RuntimeError(
            "Simulated audit failure"
        )

        with self.assertRaises(RuntimeError):
            self.replace(
                capability_ids=set(),
                expected_selected={self.capability.pk},
            )

        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )

    def test_audit_failure_rolls_back_replacement(self):
        self.create_grant()

        self.audit.side_effect = RuntimeError(
            "Simulated audit failure"
        )

        with self.assertRaises(RuntimeError):
            self.replace(
                capability_ids={self.adjust.pk},
                expected_selected={self.capability.pk},
            )

        self.assertEqual(
            self.grant_ids(),
            {self.capability.pk},
        )
