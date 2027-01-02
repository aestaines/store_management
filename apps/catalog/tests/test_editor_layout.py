"""Keep a new, removed or permission-filtered catalog field from disappearing in tabs."""
from django import forms
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from apps.catalog.templatetags.catalog_editor import catalog_editor_layout


class EditorForm(forms.Form):
    name = forms.CharField()
    sku = forms.CharField()
    selling_price = forms.DecimalField()
    size = forms.CharField(required=False)
    color = forms.CharField(required=False)
    measure_mode = forms.ChoiceField(choices=[("", "Standard"), ("weight", "Weight")], required=False)
    image = forms.ImageField(required=False)
    future_option = forms.CharField(required=False)
    future_required = forms.CharField()
    token = forms.CharField(widget=forms.HiddenInput(), required=False)


class CatalogEditorLayoutTests(SimpleTestCase):
    def test_partition_keeps_each_visible_field_and_new_fields(self):
        form = EditorForm()
        layout = catalog_editor_layout(form, "variant")
        required = [i["field"].name for i in layout["required"]]
        self.assertEqual(required, ["name", "sku", "selling_price", "future_required"])
        self.assertEqual(layout["active"], "attributes")
        groups = {tab["key"]: [i["field"].name for i in tab["items"]] for tab in layout["tabs"]}
        self.assertEqual(groups, {
            "attributes": ["size", "color"], "selling": ["measure_mode"],
            "media": ["image"], "more": ["future_option"],
        })
        self.assertCountEqual(required + [name for group in groups.values() for name in group],
                              [field.name for field in form.visible_fields()])
        html = render_to_string("catalog/_organized_fields.html", {"form": form, "editor_kind": "variant"})
        for field in form.visible_fields():
            self.assertEqual(html.count(f'data-catalog-field="{field.name}"'), 1)
        self.assertEqual(html.count('name="token"'), 1)
        self.assertIn('data-catalog-tabs role="tablist"', html)

    def test_bound_error_activates_optional_tab_and_summary_links(self):
        form = EditorForm(dict(name="Dress", sku="DRESS-1", selling_price="250", size="M",
                               color="Red", future_required="x", measure_mode="invalid"))
        self.assertFalse(form.is_valid())
        layout = catalog_editor_layout(form, "variant")
        self.assertEqual(layout["active"], "selling")
        self.assertEqual([field.name for field in layout["errors"]], ["measure_mode"])
        html = render_to_string("catalog/_organized_fields.html", {"form": form, "editor_kind": "variant"})
        self.assertIn('data-active-tab="selling"', html)
        self.assertIn('href="#id_measure_mode"', html)
        self.assertIn('value="Red"', html)
        self.assertIn('value="M"', html)

    def test_tabs_disappear_when_fields_are_not_authorized(self):
        form = EditorForm()
        for field in ("sku", "selling_price", "future_required", "future_option", "image", "measure_mode", "size", "color"):
            form.fields.pop(field)
        layout = catalog_editor_layout(form, "variant")
        self.assertEqual([i["field"].name for i in layout["required"]], ["name"])
        self.assertEqual(layout["tabs"], [])
