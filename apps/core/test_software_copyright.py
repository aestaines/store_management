from django.template.loader import render_to_string
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone


class SoftwareCopyrightTests(SimpleTestCase):
    def test_shared_notice(self):
        html = render_to_string("partials/_copyright.html")
        self.assertIn("AESBizNiz Technologies. All rights reserved.", html)
        self.assertIn(str(timezone.localdate().year), html)
        self.assertIn(reverse("software_about"), html)

    def test_public_about_page(self):
        response = self.client.get(reverse("software_about"))
        self.assertContains(response, "Copyright and intellectual property")
        self.assertContains(response, "Third-party software")
