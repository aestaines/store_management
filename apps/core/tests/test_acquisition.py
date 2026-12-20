from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.core.models import BusinessSubscription, RegistrationRequest, SubscriptionPlan


class AcquisitionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = User.objects.create_superuser("admin", "admin@example.test", "test")
        self.user = User.objects.create_user(username="other")
        self.plan = SubscriptionPlan.objects.create(code="private-plan", version=1, price=500, cycle="monthly")
        self.visibility = reverse("core:visibility", args=[self.plan.pk])
        self.data = dict(business="Test Mart", contact="Mila", email="mila@example.test", branches=1, consent="on")

    def test_explicit_listing_and_manual_setup(self):
        for url in ("/", "/features/", "/pricing/", "/register/"):
            self.assertNotContains(self.client.get(url), "Private Plan")
        self.client.post("/register/", {**self.data, "plan": self.plan.pk})
        self.assertFalse(RegistrationRequest.objects.exists())
        self.client.force_login(self.admin)
        self.client.post(self.visibility, {"visibility": "show"})
        self.assertRedirects(self.client.get(reverse("core:subscription_edit", args=[self.plan.pk])),
                             reverse("core:subscription_plans"))
        self.client.logout()
        self.assertContains(self.client.get("/pricing/"), "Private Plan")
        for _ in range(2):
            self.assertRedirects(self.client.post("/register/", {**self.data, "plan": self.plan.pk}),
                                 "/register/received/")
        lead = RegistrationRequest.objects.get()
        self.assertIn("500.00", lead.requested_terms)
        self.assertEqual(User.objects.count(), 2)
        self.assertFalse(BusinessSubscription.objects.exists())
        queue = reverse("core:requests")
        update = reverse("core:update_request", args=[lead.pk])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(queue).status_code, 403)
        self.assertEqual(self.client.post(update, {"status": "closed"}).status_code, 403)
        self.assertEqual(self.client.post(self.visibility, {"visibility": "hide"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:notifications")), "new registration request")
        self.assertContains(self.client.get(queue, {"q": "Mila"}), "Test Mart")
        self.assertRedirects(self.client.post(update, {"status": "contacted"}), queue)
        self.assertNotContains(self.client.get(queue, {"status": "new"}), "Test Mart")
        self.client.post(self.visibility, {"visibility": "hide"})
        self.assertNotContains(self.client.get("/pricing/"), "Private Plan")

    def test_consent_and_throttling(self):
        for _ in range(10):
            self.client.post("/register/", {**self.data, "consent": False})
        self.assertEqual(self.client.post("/register/", self.data).status_code, 429)
        self.assertFalse(RegistrationRequest.objects.exists())
