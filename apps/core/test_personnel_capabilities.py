from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from django.core.exceptions import PermissionDenied

from .personnel_capabilities import position_capability_preview


class PersonnelCapabilityPreviewTests(TestCase):
    POS = "aes.retail.pos.open"
    STOCK = "aes.retail.inventory.view"

    def setUp(self):
        prefix = "apps.core.personnel_capabilities."
        for name in ("validated_personnel_membership", "UserStoreAssignment",
                     "PersonnelPositionAssignment", "deployment_catalog", "module_status"):
            patcher = patch(prefix + name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.user = SimpleNamespace(pk=7)
        self.member = self.validated_personnel_membership.return_value
        self.member.business_entity_id = 10
        self.member.permission_overrides.values_list.return_value = []
        self.UserStoreAssignment.objects.filter.return_value.exists.return_value = True
        self.position = self.PersonnelPositionAssignment.objects.filter.return_value.select_related.return_value
        from unittest.mock import MagicMock
        self.appointment = MagicMock()
        self.position.__getitem__.return_value = [self.appointment]
        self.bundles = self.appointment.position.recommended_roles.filter.return_value.values_list
        self.bundles.return_value = [[self.POS]]
        self.deployment_catalog.return_value = {
            "aes.retail.pos": {"actions": {"open": "accounts.use_pos"}, "delegates": {}},
            "aes.retail.inventory": {"actions": {"view": "accounts.view_inventory"}, "delegates": {}},
        }
        self.module_status.return_value.ready = True

    def preview(self, business_id=10):
        return position_capability_preview(user=self.user, business_id=business_id, branch_id=20)

    def test_inherited_actions(self):
        self.assertEqual(self.preview(), {self.POS})

    def test_custom_position_combines_actions(self):
        self.bundles.return_value = [[self.POS], [self.STOCK]]
        self.assertEqual(self.preview(), {self.POS, self.STOCK})

    def test_canonical_individual_allow(self):
        self.member.permission_overrides.values_list.return_value = [(self.STOCK, "allow")]
        self.assertEqual(self.preview(), {self.POS, self.STOCK})

    def test_legacy_deny_blocks_inherited_action(self):
        self.member.permission_overrides.values_list.return_value = [("use_pos", "deny")]
        self.assertEqual(self.preview(), set())

    def test_other_business_denied(self):
        self.assertEqual(self.preview(business_id=11), set())

    def test_unassigned_branch_denied(self):
        self.UserStoreAssignment.objects.filter.return_value.exists.return_value = False
        self.assertEqual(self.preview(), set())

    def test_unready_module_denied(self):
        self.module_status.return_value.ready = False
        self.assertEqual(self.preview(), set())

    def test_invalid_membership_denied(self):
        self.validated_personnel_membership.side_effect = PermissionDenied
        self.assertEqual(self.preview(), set())

    def test_ambiguous_position_denied(self):
        self.position.__getitem__.return_value = [self.appointment, self.appointment]
        self.assertEqual(self.preview(), set())

    def test_position_change_reflected(self):
        self.assertEqual(self.preview(), {self.POS})
        self.bundles.return_value = [[self.STOCK]]
        self.assertEqual(self.preview(), {self.STOCK})
