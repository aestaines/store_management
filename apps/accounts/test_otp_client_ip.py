from django.test import RequestFactory, SimpleTestCase

from .otp_client_ip import resolve_client_ip


class OTPClientIPTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_ipv4(self):
        self.assertEqual(resolve_client_ip(self.factory.get("/", REMOTE_ADDR="192.0.2.1")), "192.0.2.1")

    def test_ipv6_normalized(self):
        self.assertEqual(resolve_client_ip(self.factory.get("/", REMOTE_ADDR="2001:0db8::1")), "2001:db8::1")

    def test_mapped_ipv6_normalized(self):
        self.assertEqual(resolve_client_ip(self.factory.get("/", REMOTE_ADDR="::ffff:192.0.2.1")), "192.0.2.1")

    def test_forwarded_headers_ignored(self):
        request = self.factory.get("/", REMOTE_ADDR="192.0.2.1", HTTP_X_FORWARDED_FOR="198.51.100.2", HTTP_X_REAL_IP="198.51.100.3", HTTP_FORWARDED="for=198.51.100.4")
        self.assertEqual(resolve_client_ip(request), "192.0.2.1")

    def test_invalid_addresses_rejected(self):
        for value in ("", "unknown", "192.0.2.1:80", "fe80::1%eth0", "192.0.2.1, 198.51.100.2", None, 123):
            with self.subTest(value=value):
                request = self.factory.get("/")
                request.META["REMOTE_ADDR"] = value
                self.assertIsNone(resolve_client_ip(request))

    def test_missing_peer_not_replaced_by_header(self):
        request = self.factory.get("/", HTTP_X_FORWARDED_FOR="192.0.2.1")
        request.META.pop("REMOTE_ADDR", None)
        self.assertIsNone(resolve_client_ip(request))
