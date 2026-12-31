from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from apps.catalog.models import Product, ProductVariant


class WeighingCardTests(SimpleTestCase):
    def test_photo_fallback(self):
        for variant_photo, product_photo, expected in (
            ("", "pork.jpg", "pork.jpg"),
            ("cut.jpg", "pork.jpg", "cut.jpg"),
            ("cut.jpg", "", "cut.jpg"),
            ("", "", None),
        ):
            with self.subTest(variant=variant_photo, product=product_photo):
                product = Product(name="Pork", image=product_photo)
                variant = ProductVariant(pk=1, product=product, image=variant_photo)
                html = render_to_string("sales/weighing.html", {"cards": [variant], "user": AnonymousUser()})
                photo = html.split('class="ws-photo">')[1].split("</div>")[0]
                if expected:
                    self.assertIn(expected, photo)
                else:
                    self.assertNotIn("<img", photo)
                    self.assertIn("fa-weight-scale", photo)
