import datetime as dt

from django import forms

from apps.core.forms import BootstrapFormMixin
from apps.core.scope import scope_store
from apps.stores.models import Store
from apps.stores.selectors import get_active_store

from .models import Expense, ExpenseCategory
from .scope import available_categories

EXPENSE_FIELDS = ["store", "category", "expense_date", "amount", "payee", "description"]


class ExpenseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["store", "category", "expense_date", "amount", "payee", "description", "receipt"]
        widgets = {"expense_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, user, branch=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if branch is not None:
            # Never render a raw media URL for an existing receipt.
            self.fields["receipt"].widget = forms.FileInput(attrs={"class": "form-control"})
        stores = Store.objects.filter(is_active=True)
        stores = stores.filter(pk=branch.pk) if branch is not None else scope_store(stores, user, "pk")
        self.fields["store"].queryset = stores
        categories = available_categories(branch)
        self.fields["category"].queryset = categories.filter(is_active=True) | categories.filter(pk=self.instance.category_id)
        if not self.instance.pk:
            self.fields["store"].initial = branch or get_active_store(user)
            self.fields["expense_date"].initial = dt.date.today

    def clean_expense_date(self):
        value = self.cleaned_data["expense_date"]
        if value > dt.date.today() + dt.timedelta(days=1):
            raise forms.ValidationError("The expense date cannot be in the future.")
        return value


class ExpenseCategoryForm(BootstrapFormMixin, forms.ModelForm):
    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        taken = ExpenseCategory.objects.filter(
            business_entity_id=self.instance.business_entity_id, name__iexact=name,
        ).exclude(pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError("This business already has a category with that name.")
        return name

    def clean_is_active(self):
        active = self.cleaned_data["is_active"]
        if not active and self.instance.pk and self.instance.is_active and self.instance.expenses.exists():
            raise forms.ValidationError("This category is already used by expenses.")
        return active

    class Meta:
        model = ExpenseCategory
        fields = ["name", "is_active"]
