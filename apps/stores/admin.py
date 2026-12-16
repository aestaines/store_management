from django.contrib import admin

from .models import BusinessEntity, POSTerminal, Store, Warehouse

@admin.register(BusinessEntity)
class BusinessEntityAdmin(admin.ModelAdmin):
    readonly_fields = ("primary_owner",)
    list_display = ("registered_name", "code", "primary_owner", "is_active")
    search_fields = ("registered_name", "business_name", "code")
admin.site.register(Store)
admin.site.register(Warehouse)

admin.site.register(POSTerminal)
