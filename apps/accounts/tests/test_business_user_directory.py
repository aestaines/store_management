from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import BusinessEntityStaffMembership


class BusinessUserDirectoryTests(TestCase):
    def test_directory_is_scoped_and_searchable(self):
        User = get_user_model()
        owner, delegate, other, staff, foreign = [User.objects.create_user(username=n, email=n+"@example.com")
            for n in ("directoryowner", "directorydelegate", "directoryother", "directorystaff", "directoryforeign")]
        staff.first_name = "Juan"
        staff.last_name = "Cruz"
        staff.save()
        a = create_business_entity(owner=owner, code="DIRA", registered_name="Directory A")
        b = create_business_entity(owner=other, code="DIRB", registered_name="Directory B")
        add_business_administrator(actor=owner, business_entity=a, user=delegate)
        for entity, user, creator in ((a, staff, owner), (b, foreign, other)):
            BusinessEntityStaffMembership.objects.create(business_entity=entity, user=user,
                created_by=creator, role="Store Manager", employee_id="D1")
        url = reverse("accounts:business_user_list")
        for actor in (owner, delegate):
            self.client.force_login(actor)
            response = self.client.get(url)
            self.assertContains(response, "Juan Cruz - directorystaff")
            self.assertNotContains(response, "directoryforeign")
            self.assertContains(self.client.get(url, {"q": "Juan Cruz"}), "directorystaff")
            self.assertEqual(self.client.get(url, {"business": b.pk}).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 405)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(url).status_code, 403)
