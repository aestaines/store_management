from django.test import Client
from django.urls import reverse

from apps.accounts.models import UserSession
from apps.core.testing import RoleTestCase


class SessionManagementTests(RoleTestCase):
    def sign_in(self, username):
        client = Client()
        client.post(reverse("accounts:login"), {"username": username, "password": self.password})
        return client

    def test_lists_only_my_active_sessions_and_marks_current(self):
        a, b = self.sign_in("cashier"), self.sign_in("cashier")
        self.sign_in("owner")
        resp = a.get(reverse("accounts:sessions"))
        sessions = resp.context["sessions"]
        self.assertEqual(len(sessions), 2)
        self.assertEqual([s.is_current for s in sessions].count(True), 1)

    def test_revoke_other_session(self):
        a, b = self.sign_in("cashier"), self.sign_in("cashier")
        key = b.session.session_key
        resp = a.post(reverse("accounts:session_revoke", args=[key]))
        self.assertRedirects(resp, reverse("accounts:sessions"))
        self.assertEqual(b.get(reverse("dashboard:index")).status_code, 302)
        self.assertEqual(a.get(reverse("dashboard:index")).status_code, 200)

    def test_cannot_revoke_current_session_this_way(self):
        a = self.sign_in("cashier")
        a.post(reverse("accounts:session_revoke", args=[a.session.session_key]))
        self.assertEqual(a.get(reverse("dashboard:index")).status_code, 200)

    def test_cannot_revoke_someone_elses_session(self):
        owner = self.sign_in("owner")
        cashier = self.sign_in("cashier")
        resp = cashier.post(reverse("accounts:session_revoke", args=[owner.session.session_key]))
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(owner.get(reverse("dashboard:index")).status_code, 200)

    def test_sign_out_all_other_sessions(self):
        a, b, c = (self.sign_in("cashier") for _ in range(3))
        a.post(reverse("accounts:session_revoke_others"))
        self.assertEqual(b.get(reverse("dashboard:index")).status_code, 302)
        self.assertEqual(c.get(reverse("dashboard:index")).status_code, 302)
        self.assertEqual(a.get(reverse("dashboard:index")).status_code, 200)
        self.assertEqual(UserSession.objects.filter(user=self.cashier).count(), 1)
