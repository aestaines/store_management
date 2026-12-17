from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import BusinessEntityStaffMembership


class AdministratorUserOptionsTests(TestCase):
    def setUp(self):
        self.User = get_user_model()
        self.owner = self.user("owner")
        self.other = self.user("other")
        self.delegate = self.user("delegate")
        self.a = create_business_entity(owner=self.owner, code="SEA", registered_name="Search A")
        self.b = create_business_entity(owner=self.other, code="SEB", registered_name="Search B")
        add_business_administrator(actor=self.owner, business_entity=self.a, user=self.delegate)
        self.staff = self.user("eligible", first_name="Juan", last_name="Cruz")
        self.foreign = self.user("foreign")
        self.staff_membership = self.membership(self.a, self.staff, "EMP-123")
        self.foreign_membership = self.membership(self.b, self.foreign, "EMP-123")
        self.url = reverse("stores:administrator_user_options", args=[self.a.pk])
        self.client.force_login(self.owner)

    def user(self, name, **kwargs):
        return self.User.objects.create_user(username=name, email=name+"@example.com", **kwargs)

    def membership(self, entity, user, employee_id):
        return BusinessEntityStaffMembership.objects.create(
            business_entity=entity, user=user, employee_id=employee_id,
            created_by=entity.primary_owner,
            role="Store Manager", is_active=True, lifecycle_status="active")

    def test_search_and_scope(self):
        for query in ("Juan Cruz", "eligible", "EMP-123", "eligible@example.com"):
            response = self.client.get(self.url, {"q": query})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(response.json()["results"], [{
                "id": self.staff.pk, "label": "Juan Cruz - eligible",
                "employee_id": "EMP-123", "photo_url": "",
            }])
        self.assertEqual(self.client.get(self.url, {"q": "foreign"}).json()["results"], [])

    def test_denied_requests(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)
        self.client.force_login(self.delegate)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_inactive_excluded(self):
        self.staff.is_active = False
        self.staff.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.url).json()["results"], [])

    def test_pagination(self):
        for i in range(21):
            self.membership(self.a, self.user("candidate%02d" % i), "PAGE-%02d" % i)
        first = self.client.get(self.url).json()
        second = self.client.get(self.url, {"page": 2}).json()
        self.assertEqual(len(first["results"]), 20)
        self.assertTrue(first["has_more"])
        self.assertEqual(len(second["results"]), 2)
        self.assertFalse(second["has_more"])
        self.assertFalse({u["id"] for u in first["results"]} & {u["id"] for u in second["results"]})

    def test_photo_links_are_business_scoped_and_protected(self):
        from apps.accounts.models import PersonnelPhoto
        PersonnelPhoto.objects.create(membership=self.staff_membership, content=b"test-photo")
        PersonnelPhoto.objects.create(membership=self.foreign_membership, content=b"foreign-photo")
        result = self.client.get(self.url).json()["results"]
        photo_url = reverse("accounts:personnel_photo", args=[self.staff_membership.pk])
        foreign_url = reverse("accounts:personnel_photo", args=[self.foreign_membership.pk])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["photo_url"], photo_url)
        response = self.client.get(photo_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(self.client.get(foreign_url).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(photo_url).status_code, 404)
