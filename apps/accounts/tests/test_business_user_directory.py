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

    def test_unified_directory_deduplicates_within_business_only(self):
        User = get_user_model()
        owner, delegate, other = [User.objects.create_user(username=n, email=n+"@example.com")
            for n in ("unifiedowner", "unifieddelegate", "unifiedother")]
        a = create_business_entity(owner=owner, code="UNIA", registered_name="Unified A")
        b = create_business_entity(owner=owner, code="UNIB", registered_name="Unified B")
        c = create_business_entity(owner=other, code="UNIC", registered_name="Unified C")
        for entity in (a, b, c):
            add_business_administrator(actor=entity.primary_owner, business_entity=entity, user=delegate)
        BusinessEntityStaffMembership.objects.create(business_entity=a, user=delegate,
            created_by=owner, role="Store Manager", employee_id="UNI-1")
        self.client.force_login(owner)
        url = reverse("accounts:business_user_list")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        rows = list(response.context["page_obj"])
        self.assertEqual(len(rows), 4)
        self.assertEqual({(row["business_entity_id"], row["user_id"]) for row in rows},
            {(a.pk, owner.pk), (b.pk, owner.pk), (a.pk, delegate.pk), (b.pk, delegate.pk)})
        combined = next(row for row in rows if row["business_entity_id"] == a.pk and row["user_id"] == delegate.pk)
        self.assertEqual(combined["admin_role"], "administrator")
        self.assertEqual(combined["staff_role"], "Store Manager")
        self.assertEqual(combined["employee_id"], "UNI-1")
        self.assertContains(response, "Primary Owner")
        self.assertContains(response, "Business Administrator")
        self.assertNotContains(response, "Unified C")
        filtered = self.client.get(url, {"q": "UNI-1"})
        self.assertEqual(len(filtered.context["page_obj"]), 1)
        self.assertEqual(filtered.context["page_obj"][0]["user_id"], delegate.pk)
        filtered = self.client.get(url, {"business": b.pk})
        self.assertEqual(len(filtered.context["page_obj"]), 2)
