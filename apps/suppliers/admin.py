from django.contrib import admin
from apps.core.master_admin import MasterDataAdmin

from .models import Supplier, SupplierProduct

admin.site.register(Supplier, MasterDataAdmin)
admin.site.register(SupplierProduct)
