from django.contrib import admin

from .models import BusinessEntity, Store, Warehouse

admin.site.register(BusinessEntity)
admin.site.register(Store)
admin.site.register(Warehouse)
