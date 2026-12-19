from django import forms
from django.core.exceptions import PermissionDenied
from apps.stores.models import Store
from .personnel_photos import normalize_photo
from .models import BusinessEntityStaffMembership
from .business_access import business_entities_for_user
from .business_permission_service import has_business_permission


def personnel_manageable_entities(actor):
    entities = business_entities_for_user(actor)
    if actor.is_superuser:
        return entities
    return entities.filter(pk__in=[entity.pk for entity in entities
                                  if has_business_permission(actor, entity, "personnel.manage")])


def onboarding_entities(actor, selected=""):
    entities = [e for e in personnel_manageable_entities(actor)
                if has_business_permission(actor, e, "staff_access.manage")]
    if selected:
        entities = [e for e in entities if str(e.pk) == selected]
    if not entities:
        raise PermissionDenied
    return entities


class PersonnelProvisionForm(forms.Form):
    photo = forms.FileField(required=False, widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        return normalize_photo(upload) if upload else None

    business_entity = forms.ModelChoiceField(queryset=None)
    primary_branch = forms.ModelChoiceField(
        queryset=Store.objects.none(), required=False, empty_label="Assign later",
    )
    employee_id = forms.CharField(max_length=50)
    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    role = forms.ChoiceField(choices=BusinessEntityStaffMembership._meta.get_field("role").choices)

    def __init__(self, *args, actor, selected="", **kwargs):
        super().__init__(*args, **kwargs)
        entities = personnel_manageable_entities(actor)
        if selected:
            if not selected.isascii() or not selected.isdecimal() or len(selected) > 19:
                raise PermissionDenied
            entities = entities.filter(pk=selected)
            if not entities.exists():
                raise PermissionDenied
        self.fields["business_entity"].queryset = entities
        choices = list(entities[:2])
        if len(choices) == 1:
            entity = choices[0]
            self.initial["business_entity"] = entity.pk
            if has_business_permission(actor, entity, "staff_access.manage"):
                self.fields["primary_branch"].queryset = Store.objects.filter(
                    business_entity=entity, is_active=True
                ).order_by("name", "pk")
        if not self.fields["primary_branch"].queryset.exists() and not self.data.get("primary_branch"):
            del self.fields["primary_branch"]
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"


class PersonnelEditForm(forms.Form):
    role = forms.ChoiceField(required=False, choices=BusinessEntityStaffMembership._meta.get_field("role").choices, widget=forms.Select(attrs={"class": "form-select"}))
    photo = forms.FileField(required=False, widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}))
    remove_photo = forms.BooleanField(required=False)

    def clean_photo(self):
        upload = self.cleaned_data.get("photo")
        return normalize_photo(upload) if upload else None

    def clean(self):
        data = super().clean()
        if data.get("photo") and data.get("remove_photo"):
            raise forms.ValidationError("Choose either replacement or removal, not both.")
        return data

    employee_id = forms.CharField(max_length=50, widget=forms.TextInput(attrs={"class": "form-control"}))

