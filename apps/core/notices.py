"""Billing events persist with the transaction. Email is best effort after commit."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.branded_email import send_branded_email
from apps.accounts.business_access import business_entities_for_user
from apps.accounts.models import User
from .models import BillingNotice, RegistrationRequest
from .utils import listing_pagination


def inbox(user):
    rows = BillingNotice.objects.filter(recipient=user, platform=user.is_superuser)
    if not user.is_superuser:
        businesses = business_entities_for_user(user).filter(primary_owner=user)
        rows = rows.filter(statement__subscription__business__in=businesses)
    return rows


def unread(user):
    count = inbox(user).filter(read_at=None).count()
    if user.is_superuser:
        count += RegistrationRequest.objects.filter(status="new").count()
    return count


def _email(user_id, notice_id, url):
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user and user.email:
        notice = inbox(user).filter(pk=notice_id).first()
        if notice:
            send_branded_email(f"AESBizNiz | {notice.title}", f"{notice.message}\n\nView statement\n{url}",
                               user.email, action_url=url, action_label="View statement")


def notify(request, bill):
    business = bill.subscription.business
    path = reverse("core:statement", args=[bill.pk])
    url = settings.BILLING_SITE_URL + path if settings.BILLING_SITE_URL else request.build_absolute_uri(path)

    def deliver(user, title, text, platform=False):
        body = f"{business.registered_name} · Statement #{bill.pk} · ₱{bill.amount:,.2f}\n{text}"
        notice = BillingNotice.objects.create(recipient=user, statement=bill, platform=platform,
                                              title=title, message=body)

        def send_notice():
            _email(user.pk, notice.pk, url)

        transaction.on_commit(send_notice, robust=True)

    if bill.status == "review":
        for admin in User.objects.filter(is_active=True, is_superuser=True):
            deliver(admin, "Payment needs review", "Check the proof against the receiving account.", True)
        title, text = "Payment proof received", "Verification is pending. Your term has not changed yet."
    elif bill.status == "paid":
        end = timezone.localtime(bill.renewed_until).strftime("%d %b %Y, %H:%M %Z")
        title, text = "Payment verified", f"Thank you. Your subscription term now ends on {end}."
    elif bill.status == "void":
        title, text = "Statement cancelled", "No payment is required for this statement."
    else:
        title, text = "Payment proof rejected", "Open your statement for the reason and submit corrected proof."
    owner = business.primary_owner
    if owner and not owner.is_superuser and business_entities_for_user(owner).filter(pk=business.pk).exists():
        deliver(owner, title, text)


@login_required
@never_cache
@require_GET
def notifications(request):
    rows = inbox(request.user).order_by("-created_at", "-pk")
    leads = RegistrationRequest.objects.filter(status="new").count() if request.user.is_superuser else 0
    return render(request, "core/notifications.html", {**listing_pagination(request, rows), "leads": leads})


@login_required
@never_cache
@require_POST
def open_notice(request, pk):
    notice = get_object_or_404(inbox(request.user), pk=pk)
    if not notice.read_at:
        notice.read_at = timezone.now()
        notice.save(update_fields=["read_at"])
    return redirect("core:statement", notice.statement_id)
