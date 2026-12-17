from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import BusinessEntityStaffMembership


class AdministratorAppointmentTests(TestCase):
    def test_owner_can_appoint_only_active_own_personnel(self):
        User = get_user_model()
        owner, staff, outsider, delegate = [
            User.objects.create_user(username=name, email=name + "@example.com")
            for name in ("appointowner", "appointstaff", "appointoutsider", "appointdelegate")]
        entity = create_business_entity(owner=owner, code="APPT", registered_name="Appointment")
        BusinessEntityStaffMembership.objects.create(business_entity=entity, user=staff,
            created_by=owner, role="Store Manager", employee_id="A1")
        add_business_administrator(actor=owner, business_entity=entity, user=delegate)
        url = reverse("stores:business_administrator_add", args=[entity.pk])
        self.client.force_login(delegate)
        self.assertEqual(self.client.post(url, {"user": outsider.pk}).status_code, 403)
        self.client.force_login(owner)
        self.assertEqual(list(self.client.get(url).context["form"].fields["user"].queryset), [staff])
        self.assertEqual(self.client.post(url, {"user": outsider.pk}).status_code, 200)
        self.assertFalse(entity.memberships.filter(user=outsider).exists())
        self.assertEqual(self.client.post(url, {"user": staff.pk}).status_code, 302)
        self.assertTrue(entity.memberships.filter(user=staff, role="administrator", is_active=True).exists())
        self.assertEqual(self.client.post(url, {"user": staff.pk}).status_code, 200)
        staff.refresh_from_db()
        self.assertIsNone(staff.store_id)
        self.assertFalse(staff.groups.exists())
