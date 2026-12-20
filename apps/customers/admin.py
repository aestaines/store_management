from django.contrib import admin
from apps.core.master_admin import MasterDataAdmin

from .models import Customer

admin.site.register(Customer, MasterDataAdmin)
