from unittest import TestCase

from .capability_resolution import resolve_capabilities


class CapabilityResolutionTests(TestCase):
    POS = "aes.retail.pos.open"
    STOCK = "aes.retail.inventory.view"
    PAYROLL = "aes.hr.payroll.approve"

    def test_inherits_arbitrary_position_capabilities(self):
        self.assertEqual(resolve_capabilities(
            eligible=[self.POS, self.STOCK], inherited=[self.STOCK],
        ), {self.STOCK})

    def test_additional_individual_grant(self):
        self.assertEqual(resolve_capabilities(
            eligible=[self.POS, self.STOCK], inherited=[self.POS],
            allowed=[self.STOCK],
        ), {self.POS, self.STOCK})

    def test_deny_wins_over_inheritance_and_allow(self):
        self.assertEqual(resolve_capabilities(
            eligible=[self.POS], inherited=[self.POS],
            allowed=[self.POS], denied=[self.POS],
        ), set())

    def test_unavailable_actions_cannot_be_granted(self):
        self.assertEqual(resolve_capabilities(
            eligible=[self.POS], inherited=[self.PAYROLL],
            allowed=[self.PAYROLL],
        ), set())

    def test_default_deny(self):
        self.assertEqual(resolve_capabilities(
            eligible=[self.POS], inherited=[],
        ), set())

    def test_position_change_removes_inherited_access(self):
        self.assertEqual(resolve_capabilities(
            eligible=[self.POS, self.STOCK], inherited=[self.STOCK],
        ), {self.STOCK})
