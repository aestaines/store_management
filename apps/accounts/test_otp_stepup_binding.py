from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase

from .models import User
from .otp_stepup_binding import disable_otp_binding


class OTPStepupBindingTests(SimpleTestCase):
    def setUp(self):
        self.user = User(pk=1, username="one", email="one@example.com", password="hash-one")
        self.nonce = "a" * 43

    def binding(self, **kwargs):
        args = {"user": self.user, "session_key": "session-one", "nonce": self.nonce}
        args.update(kwargs)
        return disable_otp_binding(**args)

    def test_stable_binding_distinct_from_raw_login_nonce(self):
        result = self.binding()
        self.assertRegex(result, r"^[0-9a-f]{64}$")
        self.assertEqual(result, self.binding())
        self.assertNotEqual(result, self.nonce)

    def test_session_and_nonce_isolation(self):
        self.assertNotEqual(self.binding(), self.binding(session_key="session-two"))
        self.assertNotEqual(self.binding(), self.binding(nonce="b" * 43))

    def test_account_isolation(self):
        other = User(pk=2, username="two", email=self.user.email, password=self.user.password)
        self.assertNotEqual(self.binding(), self.binding(user=other))

    def test_credential_changes_invalidate_binding(self):
        original = self.binding()
        self.user.email = "changed@example.com"
        changed_email = self.binding()
        self.assertNotEqual(original, changed_email)
        self.user.password = "hash-two"
        self.assertNotEqual(changed_email, self.binding())

    def test_invalid_inputs_rejected(self):
        for args in (
            {"user": AnonymousUser()}, {"session_key": ""}, {"session_key": None},
            {"nonce": "short"}, {"nonce": "!" * 43},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.binding(**args)
        self.user.is_active = False
        with self.assertRaises(ValueError):
            self.binding()
