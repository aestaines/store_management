"""Owner-controlled administrator page configuration form."""
from django import forms
from django.core import signing
from django.core.exceptions import ValidationError

from .administrator_page_access import replace_administrator_pages

SALT = "core.administrator-page-editor.v1"


class AdministratorPageAccessForm(forms.Form):
    pages = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)
    snapshot = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, actor, business_id, editor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        self.business_id = business_id
        self.editor = editor
        self.fields["pages"].choices = [
            (page["key"], page["label"])
            for group in editor["groups"] for page in group["pages"]
        ]
        self.initial["pages"] = editor["expected_selected"]
        self.initial["snapshot"] = signing.dumps({
            "actor": actor.pk, "business": business_id,
            "membership": editor["membership_id"],
            "editable": editor["expected_editable"],
            "selected": editor["expected_selected"],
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
        return data

    def save(self):
        if not self.is_valid():
            raise ValidationError("Correct the permission form before saving.")
        snapshot = self.cleaned_data["snapshot"]
        return replace_administrator_pages(
            actor=self.actor, business_id=self.business_id,
            membership_id=self.editor["membership_id"],
            page_keys=self.cleaned_data["pages"],
            expected_selected=snapshot["selected"],
            expected_editable=snapshot["editable"],
        )
