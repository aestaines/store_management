from django import forms
from .models import BusinessEntityStaffMembership
from .business_access import business_entities_for_user


class PersonnelProvisionForm(forms.Form):
    business_entity = forms.ModelChoiceField(queryset=None)
    employee_id = forms.CharField(max_length=50)
    username = forms.CharField(max_length=150)
    email = forms.EmailField()
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    role = forms.ChoiceField(choices=BusinessEntityStaffMembership._meta.get_field("role").choices)

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["business_entity"].queryset = business_entities_for_user(actor)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"


class PersonnelEditForm(forms.Form):
    employee_id = forms.CharField(max_length=50, widget=forms.TextInput(attrs={"class": "form-control"}))
