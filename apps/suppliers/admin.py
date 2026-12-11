from django.contrib import admin

from .models import Supplier, SupplierProduct

admin.site.register([Supplier, SupplierProduct])
