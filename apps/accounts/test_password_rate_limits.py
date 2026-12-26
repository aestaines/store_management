from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from .models import OTPRateLimit
from .password_rate_limits import IDENTIFIER_LIMIT, IP_LIMIT, allow_password_attempt


class PasswordRateLimitTests(TestCase):
    def attempt(self, username="unknown-user", ip="192.0.2.1"):
        return allow_password_attempt(username=username, client_ip=ip)

    def test_identifier_quota_across_ips(self):
        for i in range(IDENTIFIER_LIMIT):
            self.assertTrue(self.attempt(ip=f"192.0.2.{i+1}"))
        self.assertFalse(self.attempt(ip="192.0.2.100"))

    def test_ip_quota_across_identifiers(self):
        for i in range(IP_LIMIT):
            self.assertTrue(self.attempt(username=f"unknown-{i}"))
        self.assertFalse(self.attempt(username="another"))
        self.assertEqual(OTPRateLimit.objects.count(), IP_LIMIT + 1)

    def test_normalized_identifier_shares_quota(self):
        for _ in range(IDENTIFIER_LIMIT):
            self.assertTrue(self.attempt(username="Example"))
        self.assertFalse(self.attempt(username="ＥＸＡＭＰＬＥ", ip="192.0.2.2"))

    def test_mapped_ipv6_shares_ip_quota(self):
        for i in range(IP_LIMIT):
            self.assertTrue(self.attempt(username=f"user-{i}"))
        self.assertFalse(self.attempt(username="new", ip="::ffff:192.0.2.1"))

    def test_expired_window_resets(self):
        for _ in range(IDENTIFIER_LIMIT):
            self.assertTrue(self.attempt())
        self.assertFalse(self.attempt())
        OTPRateLimit.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertTrue(self.attempt())
        self.assertEqual(set(OTPRateLimit.objects.values_list("count", flat=True)), {1})

    def test_invalid_inputs_do_not_create_buckets(self):
        for username, ip in [("", "192.0.2.1"), (" ", "192.0.2.1"), ("x"*151, "192.0.2.1"), ("user", "bad-ip"), ("user", "fe80::1%eth0"), (None, "192.0.2.1")]:
            with self.subTest(username=username, ip=ip):
                self.assertFalse(self.attempt(username, ip))
        self.assertFalse(OTPRateLimit.objects.exists())

    def test_keys_do_not_store_raw_identifiers(self):
        self.assertTrue(self.attempt())
        for key in OTPRateLimit.objects.values_list("pk", flat=True):
            self.assertRegex(key, r"^[0-9a-f]{64}$")
