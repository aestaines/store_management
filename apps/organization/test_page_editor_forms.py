from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .page_editor_forms import PositionPageAccessForm


class PositionPageAccessFormTests(SimpleTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(pk=1)
        self.editor = {
            "position_id": 3,
            "groups": [{"module": "dashboard", "pages": [
                {"key": "dashboard.home", "label": "Dashboard"},
            ]}],
            "expected_selected": ["dashboard.home"],
            "expected_editable": ["dashboard.home"],
        }

    def form(self, data=None, business=2):
        return PositionPageAccessForm(data, actor=self.actor, business_id=business, editor=self.editor)

    @patch("apps.organization.page_editor_forms.replace_position_pages")
    def test_empty_selection_revokes_visible_grants(self, replace):
        form = self.form({"snapshot": self.form().initial["snapshot"]})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        replace.assert_called_once_with(actor=self.actor, business_id=2, position_id=3,
                                        page_keys=[], expected_selected=["dashboard.home"],
                                        expected_editable=["dashboard.home"])

    def test_tampered_snapshot_rejected(self):
        self.assertFalse(self.form({"snapshot": self.form().initial["snapshot"] + "x"}).is_valid())

    def test_cross_business_snapshot_rejected(self):
        self.assertFalse(self.form({"snapshot": self.form().initial["snapshot"]}, business=4).is_valid())

    def test_unavailable_page_rejected(self):
        self.assertFalse(self.form({"snapshot": self.form().initial["snapshot"],
                                    "pages": ["unknown.page"]}).is_valid())
