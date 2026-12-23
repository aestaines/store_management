from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from .personnel_page_forms import PersonnelPageAccessForm


class PersonnelPageFormTests(SimpleTestCase):
    def setUp(self):
        self.actor = SimpleNamespace(pk=1)
        self.editor = {
            "membership_id": 3,
            "groups": [{"module": "dashboard", "pages": [
                {"key": "dashboard.home", "label": "Dashboard", "decision": "inherit"},
                {"key": "catalog.products", "label": "Products", "decision": "deny"},
            ]}],
            "expected_editable": ["dashboard.home", "catalog.products"],
            "expected_overrides": {"catalog.products": "deny"},
        }
        self.token = self.form().initial["snapshot"]

    def form(self, data=None, **kwargs):
        params = dict(actor=self.actor, business_id=2, editor=self.editor)
        params.update(kwargs)
        return PersonnelPageAccessForm(data, **params)

    def data(self, **kwargs):
        data = {"snapshot": self.token, "page_dashboard.home": "allow",
                "page_catalog.products": "inherit"}
        data.update(kwargs)
        return data

    @patch("apps.organization.personnel_page_forms.replace_personnel_page_overrides")
    def test_allow_and_restore_inheritance(self, replace):
        form = self.form(self.data())
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        replace.assert_called_once_with(
            actor=self.actor, business_id=2, membership_id=3,
            overrides={"dashboard.home": "allow"},
            expected_overrides={"catalog.products": "deny"},
            expected_editable=["dashboard.home", "catalog.products"],
        )

    @patch("apps.organization.personnel_page_forms.replace_personnel_page_overrides")
    def test_deny_and_inherit(self, replace):
        form = self.form(self.data(**{"page_dashboard.home": "deny"}))
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(replace.call_args.kwargs["overrides"], {"dashboard.home": "deny"})

    def test_invalid_or_missing_selection(self):
        self.assertFalse(self.form(self.data(**{"page_dashboard.home": "admin"})).is_valid())
        data = self.data()
        del data["page_dashboard.home"]
        self.assertFalse(self.form(data).is_valid())

    def test_unknown_page(self):
        self.assertFalse(self.form(self.data(**{"page_platform.users": "allow"})).is_valid())

    def test_tampered_snapshot(self):
        self.assertFalse(self.form(self.data(snapshot=self.token + "x")).is_valid())

    def test_wrong_context(self):
        self.assertFalse(self.form(self.data(), business_id=9).is_valid())
        self.assertFalse(self.form(self.data(), actor=SimpleNamespace(pk=9)).is_valid())
        self.assertFalse(self.form(self.data(), editor=dict(self.editor, membership_id=9)).is_valid())

    def test_changed_available_pages(self):
        editor = dict(self.editor, groups=[], expected_editable=[])
        self.assertFalse(self.form({"snapshot": self.token}, editor=editor).is_valid())
