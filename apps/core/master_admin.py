"""Keep the Django admin from bypassing master-data lifecycle checks."""
from django.contrib import admin

from .lifecycle import reason


class MasterDataAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        if obj and reason(obj):
            return (*fields, "is_active")
        return fields

    def has_delete_permission(self, request, obj=None):
        if not super().has_delete_permission(request, obj):
            return False
        if obj is None:
            return True
        if obj._meta.label_lower == "catalog.product":
            from apps.catalog.product_deletion import check_product_deletion
            return check_product_deletion(obj).can_delete
        return not reason(obj, deleting=True)

    def get_actions(self, request):
        actions = super().get_actions(request)
        # Django's bulk delete does not call per-object has_delete_permission.
        actions.pop("delete_selected", None)
        return actions
