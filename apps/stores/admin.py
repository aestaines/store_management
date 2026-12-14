from django.contrib import admin

from .models import BusinessEntity, POSTerminal, Store, Warehouse

admin.site.register(BusinessEntity)
admin.site.register(Store)
admin.site.register(Warehouse)

admin.site.register(POSTerminal)
