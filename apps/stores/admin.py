from django.contrib import admin
from apps.core.master_admin import MasterDataAdmin

from .models import BusinessEntity, POSTerminal, Store, Warehouse

@admin.register(BusinessEntity)
class BusinessEntityAdmin(MasterDataAdmin):
    readonly_fields = ("primary_owner",)
    list_display = ("registered_name", "code", "primary_owner", "is_active")
    search_fields = ("registered_name", "business_name", "code")
admin.site.register(Store, MasterDataAdmin)
admin.site.register(Warehouse, MasterDataAdmin)

admin.site.register(POSTerminal, MasterDataAdmin)
