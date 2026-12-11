from django.contrib import admin

from .models import (Brand, Category, Product, ProductBarcode, ProductVariant, Subcategory, UnitConversion,
                     UnitOfMeasurement)

admin.site.register([Category, Subcategory, Brand, UnitOfMeasurement, UnitConversion, ProductBarcode])


class VariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 0


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "brand", "is_active")
    search_fields = ("name",)
    inlines = [VariantInline]
