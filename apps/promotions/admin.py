from django.contrib import admin
from apps.core.master_admin import MasterDataAdmin

# Register your models here.

from .models import Promotion


@admin.register(Promotion)
class PromotionAdmin(MasterDataAdmin):
    list_display = (
        "name",
        "discount_type",
        "discount_value",
        "starts_on",
        "ends_on",
        "is_active",
    )
    list_filter = (
        "is_active",
        "discount_type",
        "starts_on",
        "ends_on",
    )
    search_fields = ("name", "description", "products__name")
    filter_horizontal = ("products", "stores")
    date_hierarchy = "starts_on"