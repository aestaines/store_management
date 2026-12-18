from datetime import timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import PersonnelAcceptanceThrottle


class PersonnelThrottleTests(TestCase):
    def test_limit_shared_across_clients_and_expires(self):
        url = reverse("accounts:accept_personnel")
        for _ in range(5):
            self.assertEqual(self.client.post(url, {"code": "invalid"}).status_code, 400)
        self.assertEqual(self.client.post(url, {}).status_code, 429)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {}, REMOTE_ADDR="192.0.2.2").status_code, 400)
        PersonnelAcceptanceThrottle.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.client.post(url, {}).status_code, 400)
