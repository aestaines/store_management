from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from apps.audit_logs import services as audit
from apps.core.utils import client_ip

from .models import LoginHistory, UserSession


def _agent(request):
    return (request.META.get("HTTP_USER_AGENT", "") if request is not None else "")[:300]


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    LoginHistory.objects.create(
        user=user, username=user.get_username(), event=LoginHistory.Event.LOGIN,
        ip_address=client_ip(request), user_agent=_agent(request),
    )
    if request is not None and hasattr(request, "session"):
        if not request.session.session_key:
            request.session.save()
        UserSession.objects.update_or_create(
            session_key=request.session.session_key,
            defaults={"user": user, "ip_address": client_ip(request), "user_agent": _agent(request)},
        )
    audit.record(audit.Action.LOGIN, "accounts", request=request, user=user, message="Signed in")


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user is None:
        return
    LoginHistory.objects.create(
        user=user, username=user.get_username(), event=LoginHistory.Event.LOGOUT,
        ip_address=client_ip(request), user_agent=_agent(request),
    )
    if request is not None and hasattr(request, "session") and request.session.session_key:
        UserSession.objects.filter(session_key=request.session.session_key).delete()
    audit.record(audit.Action.LOGOUT, "accounts", request=request, user=user, message="Signed out")


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    username = str(credentials.get("username", ""))[:150]
    LoginHistory.objects.create(
        username=username, event=LoginHistory.Event.FAILED,
        ip_address=client_ip(request), user_agent=_agent(request),
    )
    audit.record(
        audit.Action.LOGIN_FAILED, "accounts", request=request, username=username,
        message=f"Failed sign-in attempt for '{username}'",
    )
