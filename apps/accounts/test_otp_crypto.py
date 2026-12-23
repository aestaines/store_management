from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .otp_crypto import code_digest, generate_challenge_id, generate_code, matches_code


class OTPCryptoTests(SimpleTestCase):
    def test_code_preserves_leading_zeroes(self):
        with patch("apps.accounts.otp_crypto.secrets.randbelow", return_value=7):
            self.assertEqual(generate_code(), "000007")

    def test_challenge_identifier_format(self):
        self.assertRegex(generate_challenge_id(), r"^[A-Za-z0-9_-]{43}$")

    @override_settings(SECRET_KEY="otp-test-key")
    def test_digest_and_verification_binding(self):
        challenge = generate_challenge_id()
        args = {"challenge_id": challenge, "user_id": 1, "code": "012345"}
        digest = code_digest(**args)
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertTrue(matches_code(**args, digest=digest))
        for changed in ({"user_id": 2}, {"challenge_id": generate_challenge_id()}, {"code": "012346"}):
            self.assertFalse(matches_code(**(args | changed), digest=digest))
        with override_settings(SECRET_KEY="different-test-key"):
            self.assertFalse(matches_code(**args, digest=digest))

    def test_invalid_codes_and_identifiers(self):
        args = {"challenge_id": generate_challenge_id(), "user_id": 1, "code": "012345"}
        digest = code_digest(**args)
        for changed in ({"code": "12345"}, {"code": "１２３４５６"}, {"code": 123456}, {"user_id": True}, {"user_id": 0}, {"challenge_id": "invalid"}):
            with self.assertRaises(ValueError):
                code_digest(**(args | changed))
            self.assertFalse(matches_code(**(args | changed), digest=digest))
        for invalid in (None, "", "g" * 64):
            self.assertFalse(matches_code(**args, digest=invalid))
