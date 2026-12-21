from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import (AuthenticationForm, PasswordChangeForm, PasswordResetForm,
                                       SetPasswordForm)
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.core.forms import BootstrapFormMixin
from apps.stores.models import BusinessEntity, Store

from . import roles
from .services import apply_role, module_permissions

User = get_user_model()


class LoginForm(BootstrapFormMixin, AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].widget.attrs.update({"autofocus": True, "placeholder": "Username"})
        self.fields["password"].widget.attrs.update({"placeholder": "Password"})


class StyledPasswordChangeForm(BootstrapFormMixin, PasswordChangeForm):
    pass


class StyledPasswordResetForm(BootstrapFormMixin, PasswordResetForm):
    pass


class StyledSetPasswordForm(BootstrapFormMixin, SetPasswordForm):
    pass


class _UniqueEmailMixin:
    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        clash = User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk)
        if clash.exists():
            raise ValidationError("Another account already uses this email address.")
        return email


class ProfileForm(_UniqueEmailMixin, BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone"]


class UserForm(_UniqueEmailMixin, BootstrapFormMixin, forms.ModelForm):
    role = forms.ChoiceField(label="Login role", choices=[])
    business_entity = forms.ModelChoiceField(
        queryset=BusinessEntity.objects.none(), required=False, label="Business entity",
        empty_label="Assign later", help_text="Only active businesses without an owner are available.",
    )
    password1 = forms.CharField(label="Password", required=False, widget=forms.PasswordInput(render_value=False))
    password2 = forms.CharField(label="Confirm password", required=False, widget=forms.PasswordInput(render_value=False))

    field_order = ["username", "first_name", "last_name", "email", "phone", "role", "business_entity", "store",
                   "is_active", "password1", "password2"]

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "phone", "store", "is_active"]

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        self.fields["email"].required = True
        if not self.instance.pk:
            self.fields["role"].choices = [(r, r) for r in (roles.BUSINESS_OWNER, roles.SUPER_ADMIN)
                                          if actor.is_superuser]
            self.fields["role"].initial = roles.BUSINESS_OWNER
            entities = BusinessEntity.objects.filter(is_active=True, primary_owner__isnull=True)
            self.fields["business_entity"].queryset = entities
            self.fields["business_entity"].label_from_instance = lambda e: f"{e.registered_name} ({e.code})"
            selected = str(self.data.get("business_entity", ""))
            branches = Store.objects.none()
            if selected.isascii() and selected.isdecimal() and len(selected) <= 19:
                branches = Store.objects.filter(business_entity__in=entities.filter(pk=selected), is_active=True)
            self.fields["store"].queryset = branches
            self.fields["store"].label = "Primary branch"
            self.fields["store"].help_text = "Optional. Select the business first."
        else:
            del self.fields["business_entity"]
            current = self.instance.role_name
            if current in (roles.BUSINESS_OWNER, roles.SUPER_ADMIN) or current not in roles.ROLE_NAMES:
                self.fields["role"].choices = [(current, current)]
                self.fields["role"].disabled = True
                self.fields["store"].disabled = True
                self.fields["store"].queryset = Store.objects.filter(pk=self.instance.store_id)
            else:
                # Preserve existing groups without allowing global job reassignment.
                self.fields["role"].choices = [(current, roles.USER)]
                self.fields["role"].disabled = True
                self.fields["store"].queryset = Store.objects.filter(Q(is_active=True) | Q(pk=self.instance.store_id))
            self.fields["role"].initial = current
        if self.instance.pk:
            self.fields["password1"].help_text = "Leave blank to keep the current password."
        else:
            self.fields["password1"].help_text = "Minimum 8 characters; not too common or all numbers."

    def clean(self):
        data = super().clean()
        if not self.instance.pk and data.get("business_entity"):
            if data.get("role") != roles.BUSINESS_OWNER or not data.get("is_active"):
                self.add_error("business_entity", "Only active business owners can be assigned a business.")
        p1, p2 = data.get("password1"), data.get("password2")
        if not self.instance.pk and not p1:
            self.add_error("password1", "A password is required for new users.")
        if p1 or p2:
            if p1 != p2:
                self.add_error("password2", "The two passwords don't match.")
            elif p1:
                try:
                    validate_password(p1, self.instance)
                except ValidationError as exc:
                    self.add_error("password1", exc)
        editing_self = self.instance.pk and self.instance.pk == self.actor.pk
        if editing_self and "role" in data and data["role"] != self.instance.role_name:
            self.add_error("role", "You can't change your own role.")
        if editing_self and not data.get("is_active", True):
            self.add_error("is_active", "You can't deactivate your own account.")
        return data

    def save(self, commit=True):
        creating = not self.instance.pk
        user = super().save(commit=False)
        password = self.cleaned_data.get("password1")
        if password:
            user.set_password(password)
        user.save()
        if not self.fields["role"].disabled:
            apply_role(user, self.cleaned_data["role"])
        if creating and self.cleaned_data.get("business_entity"):
            from .business_access import claim_existing_business_entity
            from .store_access import assign_user_to_store
            entity = self.cleaned_data["business_entity"]
            claim_existing_business_entity(actor=self.actor, business_entity=entity, owner=user)
            if user.store_id:
                branch = Store.objects.select_for_update().filter(
                    pk=user.store_id, business_entity=entity, is_active=True
                ).first()
                if not branch:
                    raise ValidationError("The selected branch is no longer available.")
                assign_user_to_store(user, branch, make_primary=True)
        return user


class RolePermissionsForm(BootstrapFormMixin, forms.Form):
    permissions = forms.ModelMultipleChoiceField(
        queryset=module_permissions(), required=False, widget=forms.CheckboxSelectMultiple,
        label="Module permissions",
    )
