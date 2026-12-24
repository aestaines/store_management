from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase


class OTPDisableTemplateTests(SimpleTestCase):
    def render_page(self, **context):
        request = RequestFactory().get("/security/verify/")
        return render_to_string("accounts/otp_disable_verify.html", context, request=request)

    def test_verification_form_and_mobile_input(self):
        html = self.render_page()
        for fragment in (
            'name="action" value="verify"',
            'name="code"',
            'inputmode="numeric"',
            'autocomplete="one-time-code"',
            'pattern="[0-9]{6}"',
            'maxlength="6"',
            'Verify and disable OTP',
            'within five minutes',
        ):
            self.assertIn(fragment, html)

    def test_cancellation_and_csrf(self):
        html = self.render_page()
        self.assertIn('name="action" value="cancel"', html)
        self.assertIn("Cancel and keep OTP enabled", html)
        self.assertEqual(html.count('name="csrfmiddlewaretoken"'), 2)

    def test_error_escaped_and_accessible(self):
        html = self.render_page(error="<script>alert(1)</script>")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn('role="alert"', html)
