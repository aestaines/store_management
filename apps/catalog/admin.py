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

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        from .replacement import linked
        if obj and linked(obj):
            return tuple(dict.fromkeys((*fields, "is_active", "made_to_order")))
        return fields
