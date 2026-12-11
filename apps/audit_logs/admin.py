from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Read-only: audit entries can be viewed here but never added, changed or deleted."""

    list_display = ("created_at", "username", "action", "module", "record_repr")
    list_filter = ("action", "module")
    search_fields = ("username", "record_repr", "message")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
