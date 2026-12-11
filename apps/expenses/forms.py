import datetime as dt

from django import forms

from apps.core.forms import BootstrapFormMixin
from apps.core.scope import scope_store
from apps.stores.models import Store
from apps.stores.selectors import get_active_store

from .models import Expense, ExpenseCategory

EXPENSE_FIELDS = ["store", "category", "expense_date", "amount", "payee", "description"]


class ExpenseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["store", "category", "expense_date", "amount", "payee", "description", "receipt"]
        widgets = {"expense_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        stores = scope_store(Store.objects.filter(is_active=True), user, "pk")
        self.fields["store"].queryset = stores
        self.fields["category"].queryset = ExpenseCategory.objects.filter(is_active=True) | ExpenseCategory.objects.filter(
            pk=self.instance.category_id)
        if not self.instance.pk:
            self.fields["store"].initial = get_active_store(user)
            self.fields["expense_date"].initial = dt.date.today

    def clean_expense_date(self):
        value = self.cleaned_data["expense_date"]
        if value > dt.date.today() + dt.timedelta(days=1):
            raise forms.ValidationError("The expense date cannot be in the future.")
        return value


class ExpenseCategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ExpenseCategory
        fields = ["name", "is_active"]
