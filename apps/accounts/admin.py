from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from django.contrib.admin.utils import unquote
from django.contrib.auth.forms import AdminPasswordChangeForm
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters

from apps.audit_logs import services as audit
from .services import terminate_sessions

from .models import BusinessEntityMembership, BusinessEntityStaffMembership, LoginHistory, User, UserSession


class StaffUserCreationForm(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")


class StaffUserChangeForm(UserChangeForm):
    class Meta(UserChangeForm.Meta):
        model = User


class SecureAdminPasswordChangeForm(AdminPasswordChangeForm):
    """Revoke tracked sessions after an administrative credential change."""

    @transaction.atomic
    def save(self, commit=True):
        if not commit:
            return super().save(commit=False)

        user = super().save(commit=True)
        terminate_sessions(user)
        return user


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    form = StaffUserChangeForm
    add_form = StaffUserCreationForm
    change_password_form = SecureAdminPasswordChangeForm
    fieldsets = DjangoUserAdmin.fieldsets + (("Store profile", {"fields": ("phone", "store")}),)
    add_fieldsets = DjangoUserAdmin.add_fieldsets + ((None, {"fields": ("email", "phone", "store")}),)
    list_display = ("username", "email", "first_name", "last_name", "is_active", "is_superuser")


    @method_decorator(sensitive_post_parameters())
    @transaction.atomic
    def user_change_password(self, request, id, form_url=""):
        target = self.get_object(request, unquote(id))

        if not self.has_change_permission(request, target):
            raise PermissionDenied

        if target is None:
            return super().user_change_password(request, id, form_url)

        if target.pk == request.user.pk:
            return redirect("accounts:password_change")

        if request.method == "POST":
            target = (
                self.get_queryset(request)
                .select_for_update()
                .filter(pk=target.pk)
                .first()
            )

            if target is None:
                raise Http404

            if not self.has_change_permission(request, target):
                raise PermissionDenied

        previous_password = target.password
        old_session_key = request.session.session_key

        response = super().user_change_password(
            request, id, form_url
        )

        if request.method == "POST":
            target.refresh_from_db(fields=["password"])

            if target.password != previous_password:
                new_session_key = request.session.session_key

                if (
                    old_session_key
                    and new_session_key
                    and old_session_key != new_session_key
                ):
                    UserSession.objects.filter(
                        user_id=request.user.pk,
                        session_key=old_session_key,
                    ).update(session_key=new_session_key)

                audit.record(
                    audit.Action.PASSWORD_CHANGE,
                    "accounts",
                    request=request,
                    instance=target,
                    message="Account credentials changed by an administrator.",
                )

        return response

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
