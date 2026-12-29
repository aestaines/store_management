from types import SimpleNamespace

from django.template import Context, Template
from django.test import SimpleTestCase

from .tables import Column, render_cell


class StatusBadgeTests(SimpleTestCase):
    def test_stock_levels_have_distinct_icons_and_names(self):
        for text, tone, icon in [
            ("In stock", "success", "circle-check"),
            ("Low stock", "warning", "triangle-exclamation"),
            ("Out of stock", "danger", "box-open"),
        ]:
            with self.subTest(level=text):
                cell = render_cell(SimpleNamespace(state=text), Column("Level", "state", "status_label"))
                self.assertIn("text-bg-" + tone, cell)
                self.assertIn("fa-" + icon, cell)
                self.assertIn(text, cell)

    def test_detail_and_table_share_status_and_escape_labels(self):
        template = Template('{% load ui %}{% status_badge label status %}')
        for state, tone in [("partial", "warning"), ("received", "success"), ("rejected", "danger"),
                            ("in_transit", "info"), ("unknown", "secondary")]:
            with self.subTest(state=state):
                detail = template.render(Context({"label": "<custom>", "status": state}))
                cell = render_cell(SimpleNamespace(status=state), Column("Status", "status", "status"))
                self.assertIn("&lt;custom&gt;", detail)
                self.assertIn("text-bg-" + tone, detail)
                self.assertIn("text-bg-" + tone, cell)
