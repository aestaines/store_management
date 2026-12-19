from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from .models import BusinessEntityMembership, BusinessEntityStaffMembership, LoginHistory, User, UserSession


class StaffUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")


class StaffUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = StaffUserChangeForm
    add_form = StaffUserCreationForm
    fieldsets = DjangoUserAdmin.fieldsets + (("Store profile", {"fields": ("phone", "store")}),)
    add_fieldsets = DjangoUserAdmin.add_fieldsets + ((None, {"fields": ("email", "phone", "store")}),)
    list_display = ("username", "email", "first_name", "last_name", "is_active", "is_superuser")


    def has_change_permission(self, request, obj=None):
        if obj is not None and BusinessEntityStaffMembership.objects.filter(user_id=obj.pk).exists():
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and BusinessEntityStaffMembership.objects.filter(user_id=obj.pk).exists():
            return False
        return super().has_delete_permission(request, obj)

    def get_actions(self, request):
        actions = super().get_actions(request)
        # Avoid bulk deletion bypassing individual personnel lifecycle checks.
        actions.pop("delete_selected", None)
        return actions


@admin.register(LoginHistory)
class LoginHistoryAdmin(admin.ModelAdmin):
    list_display = ("created_at", "username", "event", "ip_address")
    list_filter = ("event",)
    search_fields = ("username",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register(UserSession)


@admin.register(BusinessEntityMembership)
class BusinessEntityMembershipAdmin(admin.ModelAdmin):
    list_display = ("business_entity", "user", "role", "is_active", "updated_at")
    list_filter = ("role", "is_active")
    search_fields = ("business_entity__registered_name", "business_entity__business_name", "user__username", "user__email")


    # Membership changes must go through audited business_access services.
    # Keep this model visible for support inspection, but prevent direct edits.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
