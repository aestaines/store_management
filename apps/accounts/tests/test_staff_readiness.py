from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_branch_access import assign_staff_branch
from apps.accounts.staff_readiness import staff_activation_readiness
from apps.stores.models import Store


class StaffReadinessTests(TestCase):
    def test_configuration_never_activates_login(self):
        U = get_user_model()
        owner = U.objects.create_user(username="owner", email="owner@example.test")
        outsider = U.objects.create_user(username="outsider", email="other@example.test")
        entity = create_business_entity(owner=owner, code="A", registered_name="A")
        branch = Store.objects.create(name="Main", code="A1", business_entity=entity)
        m = provision_staff_account(actor=owner, business_entity=entity, username="staff",
                                    email="staff@example.test", role="Cashier", employee_id="E1")
        with self.assertRaises(PermissionDenied):
            staff_activation_readiness(actor=outsider, membership=m)
        self.assertFalse(staff_activation_readiness(actor=owner, membership=m)["configuration_ready"])
        assign_staff_branch(actor=owner, business_entity=entity, user=m.user, store=branch)
        result = staff_activation_readiness(actor=owner, membership=m)
        self.assertTrue(result["configuration_ready"])
        self.assertFalse(result["activation_allowed"])
        m.user.refresh_from_db()
        self.assertFalse(m.user.is_active)
        self.assertFalse(m.user.has_usable_password())
        branch.is_active = False
        branch.save(update_fields=["is_active"])
        self.assertFalse(staff_activation_readiness(actor=owner, membership=m)["configuration_ready"])
