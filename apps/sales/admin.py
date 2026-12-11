from django.contrib import admin

from .models import Payment, Sale, SaleItem, SaleReturn, SuspendedSale


class ItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0
    can_delete = False
    readonly_fields = [f.name for f in SaleItem._meta.fields]


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    """Sales are records of fact; they can be viewed here but not edited."""

    list_display = ("number", "created_at", "cashier", "total", "status")
    inlines = [ItemInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register([Payment, SaleReturn, SuspendedSale])
