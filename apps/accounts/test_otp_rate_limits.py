from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from .models import OTPRateLimit
from .otp_rate_limits import allow_request


class OTPRateLimitTests(TestCase):
    def allow(self, action="issue", user_id=1, client_ip="192.0.2.1"):
        return allow_request(action=action, user_id=user_id, client_ip=client_ip)

    def test_account_limit_across_ips(self):
        for index in range(5):
            self.assertTrue(self.allow(client_ip=f"192.0.2.{index+1}"))
        self.assertFalse(self.allow(client_ip="192.0.2.99"))
        self.assertTrue(self.allow(user_id=2))

    def test_shared_ip_limit_across_accounts(self):
        for user_id in range(1, 31):
            self.assertTrue(self.allow(user_id=user_id))
        self.assertFalse(self.allow(user_id=31))
        self.assertTrue(self.allow(user_id=32, client_ip="192.0.2.2"))

    def test_verification_independent_from_issuance(self):
        for _ in range(5):
            self.assertTrue(self.allow())
        self.assertFalse(self.allow())
        for _ in range(10):
            self.assertTrue(self.allow(action="verify"))
        self.assertFalse(self.allow(action="verify"))

    def test_verification_shared_ip_limit(self):
        for user_id in range(1, 61):
            self.assertTrue(self.allow(action="verify", user_id=user_id))
        self.assertFalse(self.allow(action="verify", user_id=61))

    def test_expired_window_resets(self):
        for _ in range(5):
            self.assertTrue(self.allow())
        self.assertFalse(self.allow())
        OTPRateLimit.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertTrue(self.allow())
        self.assertEqual(list(OTPRateLimit.objects.values_list("count", flat=True)), [1, 1])

    def test_ip_normalization(self):
        for user_id in range(1, 31):
            self.assertTrue(self.allow(user_id=user_id, client_ip="::ffff:192.0.2.1"))
        self.assertFalse(self.allow(user_id=31, client_ip="192.0.2.1"))

    def test_invalid_inputs_do_not_create_buckets(self):
        for args in ({"action": "unknown"}, {"user_id": True}, {"user_id": 0}, {"client_ip": "invalid"}, {"client_ip": "fe80::1%eth0"}):
            self.assertFalse(self.allow(**args))
        self.assertFalse(OTPRateLimit.objects.exists())

    def test_preference_account_quota_across_ips(self):
        for index in range(5):
            self.assertTrue(self.allow(action="preference", client_ip=f"192.0.2.{index+1}"))
        self.assertFalse(self.allow(action="preference", client_ip="192.0.2.99"))
        self.assertTrue(self.allow(action="preference", user_id=2))

    def test_preference_shared_ip_quota(self):
        for user_id in range(1, 31):
            self.assertTrue(self.allow(action="preference", user_id=user_id))
        self.assertFalse(self.allow(action="preference", user_id=31))
        self.assertTrue(self.allow(action="preference", user_id=32, client_ip="192.0.2.2"))

    def test_preference_quota_independent_of_login_otp(self):
        for _ in range(5):
            self.assertTrue(self.allow(action="preference"))
        self.assertFalse(self.allow(action="preference"))
        self.assertTrue(self.allow(action="issue"))
        self.assertTrue(self.allow(action="verify"))

    def test_preference_expired_window_resets(self):
        for _ in range(5):
            self.assertTrue(self.allow(action="preference"))
        self.assertFalse(self.allow(action="preference"))
        OTPRateLimit.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertTrue(self.allow(action="preference"))
