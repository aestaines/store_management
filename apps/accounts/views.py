from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import views as auth_views
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_POST

from apps.audit_logs import services as audit
from apps.core.decorators import access_required
from apps.core.utils import day_start, next_day_start, paginate, parse_date, short_user_agent

from . import roles
from .forms import (LoginForm, ProfileForm, StyledPasswordChangeForm,
                    StyledPasswordResetForm, StyledSetPasswordForm, UserForm)
from .models import LoginHistory, UserSession
from .role_display import business_roles_by_user
from .services import active_sessions, terminate_sessions, user_snapshot

User = get_user_model()
Action = audit.Action


# --------------------------------------------------------------- authentication
class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        from django.conf import settings
        if getattr(settings, "OTP_LOGIN_INTEGRATION_ENABLED", False):
            from .otp_login_integration import complete_login_form
            return complete_login_form(self, form)
        return super().form_valid(form)

    def get_success_url(self):
        from apps.stores.business_workspace_entry import login_destination
        destination = login_destination(self.request.user)
        if destination:
            return destination
        from .personnel_middleware import is_restricted_personnel
        if is_restricted_personnel(self.request.user):
            from .operational_access import landing
            return reverse(landing(self.request.user))
        return super().get_success_url()

    def get_default_redirect_url(self):
        user = self.request.user
        from apps.stores.business_workspace_entry import login_destination
        destination = login_destination(user)
        if destination:
            return destination
        if user.is_authenticated:
            from .personnel_middleware import is_restricted_personnel
            if is_restricted_personnel(user):
                from .operational_access import landing
                return reverse(landing(user))
        from apps.core.page_pilot_policy import pilot_enabled_for
        if pilot_enabled_for(user, "dashboard:index"):
            from .business_access import business_entities_for_user
            from apps.stores.workspace import current
            from apps.core.page_route_authorization import resolve_page_route_access
            if business_entities_for_user(user).exists():
                branch = current(self.request)
                if branch and resolve_page_route_access(
                    actor=user, business_id=branch.business_entity_id,
                    branch_id=branch.pk, route_name="dashboard:index",
                ).granted:
                    return reverse("dashboard:index")
                return reverse("accounts:business_user_list")
        if user.is_authenticated and not user.has_perm("accounts.view_dashboard"):
            from .business_access import business_entities_for_user
            if business_entities_for_user(user).exists():
                return reverse("accounts:business_user_list")
            if user.groups.filter(name=roles.BUSINESS_OWNER).exists():
                return reverse("accounts:profile")
        return super().get_default_redirect_url()


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    form_class = StyledPasswordChangeForm
    success_url = reverse_lazy("accounts:profile")

    def get_context_data(self, **kwargs):
        from django.conf import settings

        context = super().get_context_data(**kwargs)
        context["password_change_requires_reauthentication"] = getattr(
            settings, "OTP_LOGIN_INTEGRATION_ENABLED", False
        )
        return context

    def form_valid(self, form):
        old_key = self.request.session.session_key
        response = super().form_valid(form)  # saves and rotates the session key
        new_key = self.request.session.session_key
        if old_key and new_key:
            UserSession.objects.filter(session_key=old_key).update(session_key=new_key)
        from django.conf import settings
        from django.contrib.auth import logout

        actor = self.request.user
        enforcement_ready = getattr(
            settings, "OTP_LOGIN_INTEGRATION_ENABLED", False
        )

        if enforcement_ready:
            terminate_sessions(actor)
        else:
            terminate_sessions(actor, keep_key=new_key)

        audit.record(Action.PASSWORD_CHANGE, "accounts", request=self.request,
                     instance=actor, message="Password changed by the user")

        if enforcement_ready:
            logout(self.request)
            messages.success(
                self.request,
                "Your password was changed successfully. "
                "All devices were signed out. "
                "Please sign in again using your new password.",
            )
            return redirect("accounts:login")

        messages.success(self.request, "Your password was changed. Other devices were signed out.")
        return response


class PasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    form_class = StyledPasswordResetForm
    email_template_name = "accounts/password_reset_email.txt"
    html_email_template_name = "accounts/email/password_reset.html"
    subject_template_name = "accounts/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    # Recovery must never bypass centralized login and OTP enforcement.
    post_reset_login = False

    template_name = "accounts/password_reset_confirm.html"
    form_class = StyledSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        if user is None or not user.is_active or not user.has_usable_password():
            return None
        return user

    def form_valid(self, form):
        from django.db import transaction
        from django.contrib.auth.tokens import default_token_generator
        from django.contrib.auth.views import INTERNAL_RESET_SESSION_TOKEN
        from .models import User
        with transaction.atomic():
            locked = User.objects.select_for_update().filter(pk=form.user.pk).first()
            token = self.request.session.get(INTERNAL_RESET_SESSION_TOKEN)
            if (locked is None or not locked.is_active or not locked.has_usable_password()
                    or not default_token_generator.check_token(locked, token)):
                self.validlink = False
                return self.render_to_response(self.get_context_data())
            form.user = locked
            return self._complete_reset(form)

    def _complete_reset(self, form):
        response = super().form_valid(form)
        terminate_sessions(form.user)
        audit.record(Action.PASSWORD_CHANGE, "accounts", request=self.request, user=form.user,
                     instance=form.user, message="Password reset through the emailed link")
        return response


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


# --------------------------------------------------------------- my account
@access_required()
def profile(request):
    old = user_snapshot(request.user)
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        o, n = audit.changed_fields(old, user_snapshot(user))
        if n:
            audit.record(Action.UPDATE, "accounts", request=request, instance=user, old=o, new=n,
                         message="Profile updated")
        messages.success(request, "Your profile was updated.")
        return redirect("accounts:profile")
    from django.conf import settings
    from .account_otp import resolve_account_otp
    from .authentication_policy import OTPPolicy

    from .otp_assurance import session_assurance
    from .otp_stepup_state import eligible_user

    policy, required = resolve_account_otp(request.user)
    enforcement_ready = getattr(settings, "OTP_LOGIN_INTEGRATION_ENABLED", False)
    can_change_otp = False

    if enforcement_ready and policy is OTPPolicy.OPTIONAL:
        if required:
            can_change_otp = eligible_user(request) is not None
        else:
            can_change_otp = session_assurance(request) is not None
    otp_security = {
        "mandatory": policy is OTPPolicy.REQUIRED,
        "enabled": required,
        "bypass": settings.OTP_TEST_BYPASS,
        "enforcement_ready": enforcement_ready,
        "can_change": can_change_otp,
    }
    history = LoginHistory.objects.filter(user=request.user, event=LoginHistory.Event.LOGIN)[:8]
    return render(request, "accounts/profile.html", {"otp_security": otp_security, "form": form, "history": history, "has_profile_photo": _profile_photo_queryset(request.user).exists(), "can_edit_profile_photo": _can_edit_profile_photo(request.user)})


@access_required()
def my_sessions(request):
    current = request.session.session_key
    sessions = active_sessions(request.user)
    for s in sessions:
        s.device = short_user_agent(s.user_agent)
        s.is_current = s.session_key == current
    return render(request, "accounts/sessions.html", {"sessions": sessions})


@access_required()
@require_POST
def revoke_session(request, key):
    tracked = get_object_or_404(UserSession, user=request.user, session_key=key)
    if key == request.session.session_key:
        messages.info(request, "That is the session you are using now. Use Log out to end it.")
    else:
        from django.contrib.sessions.models import Session

        Session.objects.filter(session_key=key).delete()
        tracked.delete()
        messages.success(request, "That session was signed out.")
    return redirect("accounts:sessions")


@access_required()
@require_POST
def revoke_other_sessions(request):
    terminate_sessions(request.user, keep_key=request.session.session_key)
    messages.success(request, "All other sessions were signed out.")
    return redirect("accounts:sessions")


# --------------------------------------------------------------- user management
def _guard_target(request, target):
    """Keep personnel changes in the controlled employment lifecycle."""
    from .models import BusinessEntityStaffMembership
    if BusinessEntityStaffMembership.objects.filter(user_id=target.pk).exists():
        raise PermissionDenied("Manage personnel through Personnel Management.")
    if not request.user.is_superuser and (
        target.is_superuser or target.groups.filter(name__in=[roles.OWNER, roles.BUSINESS_OWNER]).exists()
    ):
        raise PermissionDenied


@access_required("accounts.view_users")
def user_list(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    qs = User.objects.select_related("store").prefetch_related("groups").order_by("username")
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    status = request.GET.get("status", "")
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(first_name__icontains=q)
                       | Q(last_name__icontains=q) | Q(email__icontains=q))
    from .models import BusinessEntityMembership
    memberships = BusinessEntityMembership.objects.filter(user_id=OuterRef("pk"),
        is_active=True, business_entity__is_active=True)
    qs = qs.annotate(
        owns=Exists(memberships.filter(role="owner", business_entity__primary_owner_id=OuterRef("pk"))),
        administers=Exists(memberships.filter(role="administrator")),
        owner_identity=Exists(User.objects.filter(pk=OuterRef("pk"), groups__name=roles.BUSINESS_OWNER)),
    )
    if role == roles.SUPER_ADMIN:
        qs = qs.filter(is_superuser=True)
    elif role == roles.BUSINESS_OWNER:
        qs = qs.filter(Q(owns=True) | Q(owner_identity=True), is_superuser=False)
    elif role == roles.BUSINESS_ADMINISTRATOR:
        qs = qs.filter(administers=True, is_superuser=False)
    elif role == roles.USER:
        qs = qs.filter(is_superuser=False, owns=False, owner_identity=False, administers=False)
    elif role in roles.ROLE_NAMES:
        qs = qs.filter(groups__name=role, is_superuser=False)
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)
    page_obj, querystring = paginate(request, qs, per_page=20)
    titles = business_roles_by_user([account.pk for account in page_obj.object_list])
    for account in page_obj.object_list:
        account.business_titles = titles[account.pk]
        account.account_type = (roles.SUPER_ADMIN if account.is_superuser else
                                roles.BUSINESS_OWNER if account.owns or account.owner_identity else
                                roles.BUSINESS_ADMINISTRATOR if account.administers else roles.USER)
    return render(request, "accounts/user_list.html", {
        "page_obj": page_obj, "querystring": querystring, "roles": roles.SYSTEM_ROLE_NAMES,
        "q": q, "role": role, "status": status,
    })


@access_required("accounts.manage_users")
def user_create(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    form = UserForm(request.POST or None, actor=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                audit.record(Action.CREATE, "accounts", request=request, instance=user,
                             new=user_snapshot(user), message=f"User '{user.username}' created")
        except ValidationError as exc:
            form.add_error(None, exc.messages)
        else:
            messages.success(request, f"User '{user.username}' was created.")
            return redirect("accounts:user_list")
    from apps.stores.business_choices import initial_options
    initial_options(form)
    return render(request, "form_page.html", {
        "form": form, "title": "Add platform user", "owner_setup": True,
        "subtitle": "Create an owner or platform administrator here. Use Business Users to invite business administrators and add personnel.", "back_url": reverse("accounts:user_list"),
        "submit_label": "Create user",
    })


@access_required("accounts.manage_users")
def user_edit(request, pk):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    target = get_object_or_404(User, pk=pk)
    _guard_target(request, target)
    old = user_snapshot(target)
    form = UserForm(request.POST or None, instance=target, actor=request.user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            password_set = bool(form.cleaned_data.get("password1"))
            user = form.save()
            new = user_snapshot(user)
            o, n = audit.changed_fields(old, new)
            if password_set:
                o["password"], n["password"] = "", "(changed by administrator)"
            if n:
                audit.record(Action.UPDATE, "accounts", request=request, instance=user, old=o, new=n,
                             message=f"User '{user.username}' updated")
            if old["role"] != new["role"]:
                audit.record(Action.PERMISSION_CHANGE, "accounts", request=request, instance=user,
                             old={"role": old["role"]}, new={"role": new["role"]},
                             message=f"Role of '{user.username}' changed")
            if password_set or not user.is_active:
                terminate_sessions(user)
        messages.success(request, f"User '{user.username}' was updated.")
        return redirect("accounts:user_list")
    return render(request, "form_page.html", {
        "form": form, "title": f"Edit user: {target.username}", "back_url": reverse("accounts:user_list"),
    })


@access_required("accounts.manage_users")
@require_POST
def user_toggle_active(request, pk):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    target = get_object_or_404(User, pk=pk)
    _guard_target(request, target)
    if target.pk == request.user.pk:
        messages.error(request, "You can't deactivate your own account.")
        return redirect("accounts:user_list")
    old = {"is_active": target.is_active}
    target.is_active = not target.is_active
    target.save(update_fields=["is_active"])
    if not target.is_active:
        terminate_sessions(target)
    state = "activated" if target.is_active else "deactivated"
    audit.record(Action.UPDATE, "accounts", request=request, instance=target, old=old,
                 new={"is_active": target.is_active}, message=f"User '{target.username}' {state}")
    messages.success(request, f"User '{target.username}' was {state}.")
    return redirect("accounts:user_list")


# --------------------------------------------------------------- roles
@access_required("accounts.manage_users")
def role_list(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    if request.method != "GET":
        raise PermissionDenied
    return render(request, "accounts/role_list.html", {
        "system_roles": roles.SYSTEM_ROLE_NAMES,
    })


@access_required("accounts.manage_users")
def role_edit(request, pk):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    # System account categories are fixed; legacy global grants are not editable here.
    raise PermissionDenied



# --------------------------------------------------------------- login history
@access_required("accounts.view_users")
def login_history(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    qs = LoginHistory.objects.select_related("user")
    q = request.GET.get("q", "").strip()
    event = request.GET.get("event", "")
    start = parse_date(request.GET.get("from", ""))
    end = parse_date(request.GET.get("to", ""))
    if q:
        qs = qs.filter(username__icontains=q)
    if event in dict(LoginHistory.Event.choices):
        qs = qs.filter(event=event)
    if start:
        qs = qs.filter(created_at__gte=day_start(start))
    if end:
        qs = qs.filter(created_at__lt=next_day_start(end))
    page_obj, querystring = paginate(request, qs, per_page=30)
    for row in page_obj:
        row.device = short_user_agent(row.user_agent)
    return render(request, "accounts/login_history.html", {
        "page_obj": page_obj, "querystring": querystring, "events": LoginHistory.Event.choices,
        "q": q, "event": event, "start": request.GET.get("from", ""), "end": request.GET.get("to", ""),
    })


def _own_photo_memberships(user):
    from .models import BusinessEntityStaffMembership
    return BusinessEntityStaffMembership.objects.filter(user=user, is_active=True, lifecycle_status="active", business_entity__is_active=True)


def _own_personnel_photo(user):
    from .models import PersonnelPhoto
    return PersonnelPhoto.objects.filter(membership__user=user,
        membership__is_active=True, membership__lifecycle_status="active",
        membership__business_entity__is_active=True)


def _can_edit_profile_photo(user):
    from .models import BusinessEntityStaffMembership
    return _own_photo_memberships(user).count() == 1 or not BusinessEntityStaffMembership.objects.filter(user=user).exists()


def _profile_photo_queryset(user):
    from .models import AccountProfilePhoto, BusinessEntityStaffMembership
    if _own_photo_memberships(user).count() == 1:
        return _own_personnel_photo(user)
    if not BusinessEntityStaffMembership.objects.filter(user=user).exists():
        return AccountProfilePhoto.objects.filter(user=user)
    return AccountProfilePhoto.objects.none()


@access_required()
def profile_photo(request):
    from django.http import HttpResponse, HttpResponseNotAllowed
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    photo = _profile_photo_queryset(request.user).first()
    if photo is None:
        from django.http import Http404
        raise Http404
    response = HttpResponse(bytes(photo.content), content_type="image/jpeg")
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@access_required()
@require_POST
def profile_photo_update(request):
    from .personnel_photos import update_own_photo
    from django.core.exceptions import ValidationError
    try:
        update_own_photo(actor=request.user, upload=request.FILES.get("photo"),
                         remove=request.POST.get("action") == "remove")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "Your profile photo was updated.")
    return redirect("accounts:profile")
