from django.contrib import admin

from .models import Batch, StockCount, StockLevel, StockMovement, StockReservation, StockTransfer

admin.site.register([Batch, StockLevel, StockReservation, StockTransfer, StockCount])


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    """The ledger is read-only here."""

    list_display = ("created_at", "variant", "warehouse", "movement_type", "quantity", "balance_after")
    list_filter = ("movement_type",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
