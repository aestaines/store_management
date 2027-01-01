from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from .authentication_policy import OTPPolicy, effective_policy, requires_otp, validate_test_bypass


class AuthenticationPolicyTests(SimpleTestCase):
    def test_privileged_roles_cannot_opt_out(self):
        for role in ("platform", "owner", "administrator"):
            with self.subTest(role=role):
                self.assertEqual(effective_policy(role=role), OTPPolicy.REQUIRED)
                self.assertTrue(requires_otp(effective_policy(role=role), opted_in=False))

    def test_personnel_preference(self):
        policy = effective_policy(role="user")
        self.assertEqual(policy, OTPPolicy.OPTIONAL)
        self.assertFalse(requires_otp(policy, opted_in=False))
        self.assertTrue(requires_otp(policy, opted_in=True))

    def test_unknown_role_and_invalid_policy_fail_closed(self):
        self.assertTrue(requires_otp(effective_policy(role="unknown")))
        self.assertTrue(requires_otp(None))
        self.assertTrue(requires_otp(OTPPolicy.OPTIONAL, opted_in=None))

    def test_bypass_defaults_off(self):
        self.assertFalse(validate_test_bypass(app_env="production"))
        self.assertFalse(validate_test_bypass(app_env="development", debug=True))

    def test_explicit_debug_environments_allow_bypass(self):
        for env in ("development", "test"):
            self.assertTrue(validate_test_bypass(app_env=env, raw_value="true", debug=True))

    def test_production_and_unknown_environment_reject_bypass(self):
        for env in ("production", "staging", "", None):
            with self.subTest(env=env), self.assertRaises(ImproperlyConfigured):
                validate_test_bypass(app_env=env, raw_value="true", debug=True)

    def test_non_debug_rejects_bypass(self):
        with self.assertRaises(ImproperlyConfigured):
            validate_test_bypass(app_env="development", raw_value="true", debug=False)

    def test_invalid_configuration_rejected(self):
        for value in ("yes", "1", "", None, True):
            with self.subTest(value=value), self.assertRaises(ImproperlyConfigured):
                validate_test_bypass(app_env="development", raw_value=value, debug=True)
