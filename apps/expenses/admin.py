from django.contrib import admin
from apps.core.master_admin import MasterDataAdmin

from .models import Expense, ExpenseCategory

admin.site.register(ExpenseCategory, MasterDataAdmin)
admin.site.register(Expense)
