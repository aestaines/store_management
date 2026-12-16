from django.contrib.auth import get_user_model
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.personnel import personnel_for_user


class PersonnelDirectoryTests(TestCase):
    def test_business_isolation_and_filters(self):
        U = get_user_model()
        a = U.objects.create_user(username="owner-a", email="a@example.com")
        b = U.objects.create_user(username="owner-b", email="b@example.com")
        x = create_business_entity(owner=a, code="A", registered_name="A")
        y = create_business_entity(owner=b, code="B", registered_name="B")
        m = provision_staff_account(actor=a, business_entity=x, username="cashier-a",
                                    email="ca@example.com", role="Cashier", employee_id="EMP-001")
        provision_staff_account(actor=b, business_entity=y, username="cashier-b",
                                email="cb@example.com", role="Cashier", employee_id="EMP-001")
        self.assertEqual(list(personnel_for_user(a)), [m])
        self.assertEqual(list(personnel_for_user(a, search="EMP-001")), [m])
        self.assertFalse(personnel_for_user(a, business_entity_id=y.pk).exists())
        self.assertFalse(personnel_for_user(a, search="cashier-b").exists())
        self.assertEqual(list(personnel_for_user(a, role="Cashier", status="pending")), [m])
        self.assertFalse(personnel_for_user(a, status="inactive").exists())
        self.assertFalse(personnel_for_user(a, status="pending", business_entity_id=y.pk).exists())
        self.assertFalse(personnel_for_user(a, status="active").exists())
        self.assertFalse(personnel_for_user(m.user).exists())

        m.lifecycle_status = "inactive"
        m.save(update_fields=["lifecycle_status"])
        self.assertEqual(list(personnel_for_user(a, status="inactive")), [m])
        self.assertFalse(personnel_for_user(a, status="pending").exists())
