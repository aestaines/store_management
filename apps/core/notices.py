"""Inbox events persist with the transaction. Email is best effort after commit."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.branded_email import send_branded_email
from apps.accounts.business_access import business_entities_for_user
from apps.accounts.models import BusinessEntityMembership, User
from .models import BillingNotice, RegistrationRequest
from .utils import listing_pagination


# Trusted destinations and delegated permissions. Never accept a URL from a notice.
MODULES = {
    "commerce": (None, "commerce:queue"),
    "customer_credit": (None, "customer_portal:credit_manage"),
    "personnel": ("personnel.manage", "accounts:personnel_list"),
    "subscription": (None, "core:my_subscription"),
}


def recipients(module):
    permission, _ = MODULES[module]
    roles = Q(role="owner", user_id=F("business_entity__primary_owner_id"))
    if permission:
        roles |= Q(role="administrator", permission_grants__code=permission)
    return BusinessEntityMembership.objects.filter(
        roles,
        is_active=True, business_entity__is_active=True, user__is_active=True, user__is_superuser=False,
    ).distinct()


def notify_business(business, module, title, message):
    ids = recipients(module).filter(business_entity=business).order_by().values_list("user_id", flat=True)
    BillingNotice.objects.bulk_create([
        BillingNotice(recipient_id=pk, business=business, module=module, title=title, message=message[:500])
        for pk in ids
    ])


def notify_platform_plan_request(change):
    business = change.subscription.business
    BillingNotice.objects.bulk_create([
        BillingNotice(recipient_id=pk, business=business, platform=True, module="plan_change",
                      title="Plan change requested",
                      message=f"{business.registered_name} · {business.code} · Request #{change.pk} · {change.target.public_name} v{change.target.version}"[:500])
        for pk in User.objects.filter(is_active=True, is_superuser=True).values_list("pk", flat=True)
    ])


def personnel_activated(member):
    notify_business(member.business_entity, "personnel", "Personnel account activated",
                    f"{member.business_entity.registered_name} · {member.user.display_name} completed account setup.")


def inbox(user):
    rows = BillingNotice.objects.filter(recipient=user, platform=user.is_superuser)
    billing = Q(module="billing", statement__isnull=False)
    if user.is_superuser:
        return rows.filter(billing | Q(module="plan_change", statement__isnull=True))
    businesses = business_entities_for_user(user).filter(primary_owner=user)
    allowed = billing & Q(statement__subscription__business__in=businesses)
    for module in MODULES:
        ids = recipients(module).filter(user=user).order_by().values("business_entity_id")
        allowed |= Q(module=module, business_id__in=ids, statement__isnull=True)
    return rows.filter(allowed)


def preview(user):
    return inbox(user).order_by("-created_at", "-pk")[:4]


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
    elif bill.status == "paid" and bill.initial_payment:
        end = timezone.localtime(bill.renewed_until).strftime("%d %b %Y, %H:%M %Z")
        title, text = "Subscription activated", f"Your first paid subscription term has started and ends on {end}."
    elif bill.status == "paid" and bill.upgrade_id:
        end = timezone.localtime(bill.previous_end).strftime("%d %b %Y, %H:%M %Z")
        title, text = "Upgrade verified", f"Your plan has changed. The current term still ends on {end}."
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
    if request.GET.get("actions") == "1":
        from .transaction_actions import feed
        return feed(request)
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
    if notice.module == "plan_change" and request.user.is_superuser:
        from urllib.parse import urlencode
        return redirect(reverse("core:plan_changes") + "?" + urlencode({"q": notice.business.code}))
    if notice.module in MODULES:
        destination = reverse(MODULES[notice.module][1])
        if notice.module == "personnel":
            destination += f"?business={notice.business_id}"
        return redirect(destination)
    return redirect("core:statement", notice.statement_id)


@login_required
@never_cache
@require_POST
def mark_notice(request, pk, state):
    notice = get_object_or_404(inbox(request.user), pk=pk)
    notice.read_at = timezone.now() if state == "read" else None
    notice.save(update_fields=["read_at"])
    return redirect("core:notifications")
