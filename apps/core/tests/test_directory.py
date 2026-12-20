from django.core.cache import cache
from django.forms.models import model_to_dict
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.models import BusinessSubscription, MarketApplication, RegistrationRequest


class DirectoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin", "admin@example.test", "test")
        cls.user = User.objects.create_user(username="staff")
        cls.item = MarketApplication.objects.get(slug="payroll")
        cls.manage = reverse("core:applications")
        cls.edit = reverse("core:application_edit", args=[cls.item.pk])
        cls.info = {"business": "Blue Bay", "contact": "Elsa", "email": "elsa@example.test", "branches": 3, "consent": "on"}

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_directory_search_and_stage(self):
        self.assertContains(self.client.get("/"), "Timekeeping &amp; Attendance")
        directory = self.client.get("/applications/", {"category": "people", "q": "payslip", "release": "planned"})
        self.assertContains(directory, "Payroll")
        self.assertNotContains(directory, "Inventory</h3>")
        for stage, label in [("planned", "Express interest"), ("soon", "Join waitlist"),
                             ("beta", "Request early access"), ("available", "Request subscription")]:
            MarketApplication.objects.filter(pk=self.item.pk).update(release=stage)
            self.assertContains(self.client.get("/applications/payroll/"), label)
        self.assertContains(self.client.get("/applications/pos/"), "Sample checkout")

    def test_hidden_app_and_admin_access(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.manage).status_code, 403)
        self.assertEqual(self.client.post(self.edit, {}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.manage), "Payroll")
        before = model_to_dict(self.item)
        self.assertRedirects(self.client.post(self.edit, {**before, "visible": False, "slug": "changed"}), self.manage)
        self.item.refresh_from_db()
        self.assertFalse(self.item.visible)
        self.assertEqual(self.item.slug, "payroll")
        self.client.logout()
        self.assertNotContains(self.client.get("/applications/"), "/applications/payroll/")
        self.assertNotContains(self.client.get("/"), "/applications/payroll/")
        self.assertEqual(self.client.get("/applications/payroll/").status_code, 404)
        self.assertEqual(self.client.post("/applications/payroll/request/", self.info).status_code, 404)
        self.assertFalse(RegistrationRequest.objects.exists())

    def test_interest_preserves_stage_and_is_separate_from_enrollment(self):
        url = "/applications/payroll/request/"
        self.assertNotContains(self.client.get(url), "id_plan")
        self.client.post(url, {**self.info, "consent": False})
        self.assertFalse(RegistrationRequest.objects.exists())
        for _ in range(2):
            self.assertRedirects(self.client.post(url, {**self.info, "plan": 999}), "/interest/received/")
        lead = RegistrationRequest.objects.get()
        self.assertEqual(lead.application, self.item)
        self.assertEqual(lead.requested_release, "planned")
        self.assertEqual(lead.requested_terms, "Payroll · Express interest")
        self.assertFalse(BusinessSubscription.objects.exists())
        self.assertEqual(User.objects.count(), 2)
        self.client.force_login(self.admin)
        MarketApplication.objects.filter(pk=self.item.pk).update(release="available")
        queue = reverse("core:requests")
        self.assertContains(self.client.get(queue, {"application": "payroll"}), "Express interest")
        self.assertNotContains(self.client.get(queue, {"application": "pos"}), "Blue Bay")
        result = self.client.get(self.manage, {"q": "Payroll"})
        self.assertEqual(result.context["page_obj"][0].interest, 1)

    def test_admin_add_featured_and_reorder(self):
        self.client.force_login(self.admin)
        fields = dict(name="Field Sales", slug="field", category="retail", summary="Manage field visits.",
                      features="Schedule visits", icon="calendar", position=0, visible=True, featured=True, release="soon")
        self.assertRedirects(self.client.post(reverse("core:application_new"), fields), self.manage)
        self.client.logout()
        self.assertEqual(self.client.get("/").context["products"][0].slug, "field")
