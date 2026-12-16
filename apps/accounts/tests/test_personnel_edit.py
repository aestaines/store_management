from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.personnel_edit import change_employee_id


class EmployeeIdEditTests(TestCase):
    def test_scoped_correction(self):
        U = get_user_model()
        a = U.objects.create_user(username="owner", email="a@example.com")
        b = U.objects.create_user(username="other", email="b@example.com")
        entity = create_business_entity(owner=a, code="A", registered_name="A")
        m = provision_staff_account(actor=a, business_entity=entity, username="staff",
                                    email="staff@example.com", role="Cashier", employee_id="E1")
        args = dict(business_entity=entity, user=m.user, employee_id=" e2 ")
        with self.assertRaises(PermissionDenied):
            change_employee_id(actor=b, **args)
        result = change_employee_id(actor=a, **args)
        self.assertEqual(result.employee_id, "E2")
        m.user.refresh_from_db()
        self.assertFalse(m.user.is_active)
        self.assertEqual(m.user.username, "staff")
        args["employee_id"] = " "
        with self.assertRaises(ValidationError):
            change_employee_id(actor=a, **args)
        args["employee_id"] = "e1"
        with self.assertRaises(ValidationError):
            change_employee_id(actor=a, **args)
        with self.assertRaises(ValidationError):
            provision_staff_account(actor=a, business_entity=entity, username="another",
                                    email="another@example.com", role="Cashier", employee_id="e1")
