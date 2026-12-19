"""Explicit, bounded bulk email invitations using the existing secure service."""
from smtplib import SMTPException

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .business_permission_service import has_business_permission
from .personnel_forms import personnel_manageable_entities
from .models import BusinessEntityStaffMembership
from .personnel_invitations import issue_personnel_invitation

MAX_SELECTION = 25


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def manage(request):
    entities = [e for e in personnel_manageable_entities(request.user)
                if has_business_permission(request.user, e, "staff_access.manage")]
    if not entities:
        raise PermissionDenied
    entity_id = request.POST.get("business") if request.method == "POST" else request.GET.get("business")
    entity = next((e for e in entities if str(e.pk) == entity_id), None)
    if entity_id and entity is None:
        raise PermissionDenied
    context = {"entities": entities, "entity": entity, "limit": MAX_SELECTION}
    if entity is None:
        return render(request, "accounts/personnel_bulk_invitation.html", context)
    members = BusinessEntityStaffMembership.objects.filter(
        business_entity=entity, lifecycle_status="pending", is_active=False,
        user__is_active=False).select_related("user").order_by("employee_id", "pk")
    if request.method == "POST":
        ids = request.POST.getlist("members")
        action = request.POST.get("action")
        if (not ids or len(ids) > MAX_SELECTION or len(set(ids)) != len(ids)
                or any(not value.isascii() or not value.isdecimal() or len(value) > 18 for value in ids)
                or action not in ("send", "resend") or request.POST.get("confirmed") != "yes"):
            context["error"] = "Select up to 25 personnel and confirm the invitation action."
        else:
            selected = list(members.filter(pk__in=ids))
            if len(selected) != len(ids):
                raise PermissionDenied
            results = []
            for member in selected:
                try:
                    issue_personnel_invitation(actor=request.user, membership=member,
                        resend=action == "resend",
                        acceptance_url=request.build_absolute_uri(reverse("accounts:accept_personnel")))
                except ValidationError as exc:
                    results.append((member, False, " ".join(exc.messages)))
                except (OSError, SMTPException):
                    results.append((member, False, "Email delivery failed."))
                except PermissionDenied:
                    results.append((member, False, "Authorization changed; invitation not sent."))
                    break
                else:
                    results.append((member, True, "Invitation sent."))
            context["results"] = results
    from django.core.paginator import Paginator
    context["page_obj"] = Paginator(members, MAX_SELECTION).get_page(request.GET.get("page"))
    return render(request, "accounts/personnel_bulk_invitation.html", context)
