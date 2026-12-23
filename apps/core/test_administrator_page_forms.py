from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .administrator_page_forms import AdministratorPageAccessForm


class AdministratorPageAccessFormTests(SimpleTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(pk=1)
        self.editor = {
            "membership_id": 3,
            "groups": [{"module": "dashboard", "pages": [
                {"key": "dashboard.home", "label": "Dashboard"},
            ]}],
            "expected_selected": ["dashboard.home"],
            "expected_editable": ["dashboard.home"],
        }

    def form(self, data=None, business=2, membership=3, actor=None):
        return AdministratorPageAccessForm(
            data, actor=actor or self.actor, business_id=business,
            editor={**self.editor, "membership_id": membership},
        )

    @patch("apps.core.administrator_page_forms.replace_administrator_pages")
    def test_revoke_visible_grants(self, replace):
        form = self.form({"snapshot": self.form().initial["snapshot"]})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        replace.assert_called_once_with(
            actor=self.actor, business_id=2, membership_id=3, page_keys=[],
            expected_selected=["dashboard.home"], expected_editable=["dashboard.home"],
        )

    def test_context_mismatch(self):
        data = {"snapshot": self.form().initial["snapshot"]}
        self.assertFalse(self.form(data, business=4).is_valid())
        self.assertFalse(self.form(data, membership=5).is_valid())
        self.assertFalse(self.form(data, actor=SimpleNamespace(pk=6)).is_valid())

    def test_tampering(self):
        self.assertFalse(self.form({"snapshot": self.form().initial["snapshot"] + "x"}).is_valid())

    def test_unavailable_page(self):
        self.assertFalse(self.form({"snapshot": self.form().initial["snapshot"],
                                    "pages": ["catalog.products"]}).is_valid())
