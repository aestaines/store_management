from django.core import mail
from django.test import SimpleTestCase, override_settings
from apps.accounts.branded_email import send_branded_email


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class BrandedEmailTests(SimpleTestCase):
    def test_html_and_plain_text(self):
        url = "https://example.test/accounts/accept/"
        self.assertEqual(send_branded_email("Invitation", "Private code: example\n" + url,
            "staff@example.test", action_url=url, action_label="Activate My Account"), 1)
        email = mail.outbox[0]
        self.assertIn(url, email.body)
        html, mimetype = email.alternatives[0]
        self.assertEqual(mimetype, "text/html")
        self.assertIn("AESBizNiz Technologies", html)
        self.assertIn('href="' + url + '"', html)
        self.assertIn("Activate My Account", html)

    def test_message_is_escaped(self):
        send_branded_email("Invitation", "<script>alert(1)</script>", "staff@example.test")
        html = mail.outbox[0].alternatives[0][0]
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
