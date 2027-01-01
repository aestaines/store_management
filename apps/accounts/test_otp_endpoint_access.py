from django.test import TestCase
from django.urls import reverse

from apps.stores.models import Store
from .business_access import create_business_entity
from .models import User, BusinessEntityStaffMembership, UserStoreAssignment


class OTPEndpointAccessTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="otp-route-owner", email="otp-route-owner@example.test", password="test-password")
        self.user = User.objects.create_user(username="otp-route-worker", email="otp-route-worker@example.test", password="test-password")
        business = create_business_entity(owner=self.owner, code="OTPR", registered_name="OTP Routes")
        branch = Store.objects.create(name="Main", code="OTPR1", business_entity=business)
        self.user.store = branch
        self.user.save(update_fields=["store"])
        UserStoreAssignment.objects.update_or_create(user=self.user, store=branch, defaults={"is_active": True})
        self.member = BusinessEntityStaffMembership.objects.create(
            user=self.user, business_entity=business, created_by=self.owner,
            employee_id="OTPR001", restricted_login=True, lifecycle_status="active", is_active=True)
        self.enable = reverse("accounts:otp_preference")
        self.disable = reverse("accounts:otp_disable_start")
        self.verify = reverse("accounts:otp_disable_verify")

    def test_anonymous_endpoints_require_login(self):
        for url in (self.enable, self.disable, self.verify):
            response = self.client.post(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response.url)

    def test_active_personnel_can_reach_self_service_routes(self):
        self.client.force_login(self.user)
        for url in (self.enable, self.disable):
            self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.get(self.verify), reverse("accounts:profile"), fetch_redirect_response=False)

    def test_unassured_personnel_cannot_change_preference(self):
        self.client.force_login(self.user)
        for url in (self.enable, self.disable):
            self.assertEqual(self.client.post(url, {"enabled": "true", "current_password": "test-password"}).status_code, 403)
        self.user.refresh_from_db()
        self.assertFalse(self.user.otp_enabled)

    def test_inactive_membership_still_denied(self):
        self.client.force_login(self.user)
        self.member.is_active = False
        self.member.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.verify).status_code, 403)

    def test_unassured_owner_cannot_change_preference(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.enable, {"enabled": "true", "current_password": "test-password"}).status_code, 403)
        self.assertEqual(self.client.post(self.disable, {"current_password": "test-password"}).status_code, 403)
        self.owner.refresh_from_db()
        self.assertFalse(self.owner.otp_enabled)
