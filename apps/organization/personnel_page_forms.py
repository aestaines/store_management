"""Explicit inherit/allow/deny selections for individual page exceptions."""
from django import forms
from django.core import signing
from django.core.exceptions import ValidationError

from .page_assignments import replace_personnel_page_overrides

SALT = "organization.personnel-page-editor.v1"


class PersonnelPageAccessForm(forms.Form):
    snapshot = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, actor, business_id, editor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        self.business_id = business_id
        self.editor = editor
        self.page_fields = {}
        for group in editor["groups"]:
            for page in group["pages"]:
                key = page["key"]
                name = "page_" + key
                self.page_fields[key] = name
                self.fields[name] = forms.ChoiceField(
                    label=page["label"],
                    choices=[("inherit", "Inherit"), ("allow", "Allow"), ("deny", "Deny")],
                    widget=forms.RadioSelect,
                    initial=page["decision"],
                )
        self.initial["snapshot"] = signing.dumps({
            "actor": actor.pk, "business": business_id,
            "membership": editor["membership_id"],
            "editable": editor["expected_editable"],
            "overrides": editor["expected_overrides"],
        }, salt=SALT)

    def clean_snapshot(self):
        try:
            data = signing.loads(self.cleaned_data["snapshot"], salt=SALT, max_age=3600)
        except signing.BadSignature as exc:
            raise ValidationError("Reload the permission editor before saving.") from exc
        if (data.get("actor"), data.get("business"), data.get("membership")) != (
            self.actor.pk, self.business_id, self.editor["membership_id"],
        ):
            raise ValidationError("This permission form belongs to another context.")
        if set(data["editable"]) != set(self.page_fields):
            raise ValidationError("Available pages changed. Reload before saving.")
        return data

    def clean(self):
        cleaned = super().clean()
        if self.is_bound and any(
            name.startswith("page_") and name not in self.page_fields.values()
            for name in self.data
        ):
            raise ValidationError("An unavailable page was submitted.")
        return cleaned

    def save(self):
        if not self.is_valid():
            raise ValidationError("Correct the permission form before saving.")
        snapshot = self.cleaned_data["snapshot"]
        overrides = {
            key: self.cleaned_data[name] for key, name in self.page_fields.items()
            if self.cleaned_data[name] != "inherit"
        }
        return replace_personnel_page_overrides(
            actor=self.actor, business_id=self.business_id,
            membership_id=self.editor["membership_id"],
            overrides=overrides, expected_overrides=snapshot["overrides"],
            expected_editable=snapshot["editable"],
        )
