from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse
from apps.accounts.models import AccountAppearance


class AppearanceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="appearance", email="appearance@example.test", password="Strong-pass-123")
        self.other = get_user_model().objects.create_user(username="otherappearance", email="otherappearance@example.test")
        self.url = reverse("accounts:appearance")
        self.client.force_login(self.user)

    def test_save_toggle_reset_and_isolation(self):
        self.assertContains(self.client.get(self.url), "signature")
        self.client.post(self.url, {"palette": "emerald", "mode": "system", "user": self.other.pk})
        pref = AccountAppearance.objects.get(user=self.user)
        self.assertEqual((pref.palette, pref.mode), ("emerald", "system"))
        self.assertFalse(AccountAppearance.objects.filter(user=self.other).exists())
        other_session = Client()
        other_session.force_login(self.user)
        self.assertContains(other_session.get(self.url), 'data-display-mode="system"')
        self.assertEqual(self.client.post(self.url, {"action": "toggle", "mode": "dark"}).json(), {"mode": "dark", "palette": "emerald"})
        pref.refresh_from_db()
        self.assertEqual((pref.palette, pref.mode), ("emerald", "dark"))
        self.client.post(self.url, {"action": "reset"})
        pref.refresh_from_db()
        self.assertEqual((pref.palette, pref.mode), ("signature", "light"))

    def test_invalid_and_anonymous(self):
        self.client.post(self.url, {"palette": "invalid", "mode": "dark"})
        self.assertEqual(self.client.post(self.url, {"action": "toggle", "mode": "system"}).status_code, 400)
        self.assertFalse(AccountAppearance.objects.filter(user=self.user).exists())
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_csrf_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(self.url, {"action": "toggle", "mode": "dark"}).status_code, 403)
