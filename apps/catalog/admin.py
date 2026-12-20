from django.contrib import admin
from apps.core.master_admin import MasterDataAdmin

from .models import (Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion,
                     UnitOfMeasurement)

admin.site.register([Category, Subcategory, Brand, UnitOfMeasurement], MasterDataAdmin)
admin.site.register([UnitConversion, ProductBarcode])


class VariantInline(admin.TabularInline):
    model = ProductVariant
    # Variant status changes use the dependency-aware product screen.
    readonly_fields = ("is_active",)
    can_delete = False
    extra = 0


@admin.register(Product)
class ProductAdmin(MasterDataAdmin):
    list_display = ("name", "category", "brand", "is_active")
    search_fields = ("name",)
    inlines = [VariantInline]
