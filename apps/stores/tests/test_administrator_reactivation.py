from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from apps.accounts.business_access import create_business_entity, add_business_administrator, deactivate_business_membership
from apps.accounts.models import BusinessEntityStaffMembership


class AdministratorReactivationTests(TestCase):
    def test_reactivation_prefill_is_scoped_and_read_only(self):
        User = get_user_model()
        owner, staff, outsider = [User.objects.create_user(username=n, email=n+"@example.com")
                                  for n in ("reactowner", "reactstaff", "reactoutsider")]
        entity = create_business_entity(owner=owner, code="REACT", registered_name="Reactivation")
        BusinessEntityStaffMembership.objects.create(business_entity=entity, user=staff,
            created_by=owner, role="Store Manager", employee_id="R1")
        member = add_business_administrator(actor=owner, business_entity=entity, user=staff)
        deactivate_business_membership(actor=owner, business_entity=entity, user=staff)
        self.client.force_login(owner)
        url = reverse("stores:business_administrator_add", args=[entity.pk])
        response = self.client.get(url, {"user": outsider.pk})
        self.assertNotIn("user", response.context["form"].initial)
        response = self.client.get(url, {"user": staff.pk})
        self.assertEqual(response.context["form"].initial["user"], staff.pk)
        member.refresh_from_db()
        self.assertFalse(member.is_active)
        self.assertEqual(self.client.post(url, {"user": staff.pk}).status_code, 302)
        member.refresh_from_db()
        self.assertTrue(member.is_active)
