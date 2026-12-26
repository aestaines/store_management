"""Owner-controlled granular action exceptions for active personnel."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import BusinessEntityStaffMembership, User
from apps.accounts.personnel_middleware import validated_personnel_membership
from apps.core.models import ResourceCapability

from .models import PersonnelPositionAssignment
from .page_assignments import lock_owned_business
from .permission_presentation import describe_capability, module_title
from .personnel_capability_assignments import (
    editable_capabilities, replace_personnel_capability_overrides,
)

SALT = "organization.personnel-action-editor.v1"


class PersonnelActionForm(forms.Form):
    snapshot = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, snapshot, rows, **kwargs):
        super().__init__(*args, **kwargs)
        self.expected = snapshot
        self.action_fields = {}
        for row in rows:
            key = row["id"]
            name = f"capability_{key}"
            self.action_fields[key] = name
            self.fields[name] = forms.ChoiceField(
                label=row["label"],
                choices=[("inherit", "Inherit"), ("allow", "Allow"), ("deny", "Deny")],
                widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
                initial=row["decision"],
            )
        self.initial["snapshot"] = signing.dumps(snapshot, salt=SALT)

    def clean_snapshot(self):
        try:
            previous = signing.loads(self.cleaned_data["snapshot"], salt=SALT, max_age=3600)
        except signing.BadSignature as exc:
            raise ValidationError("Reload the access exceptions before saving.") from exc
        if previous != self.expected:
            raise ValidationError("The position or available exceptions changed. Reload and review.")
        return previous

    def clean(self):
        cleaned = super().clean()
        names = set(self.action_fields.values())
        if any(name.startswith("capability_") and name not in names for name in self.data):
            raise ValidationError("An unavailable action was submitted.")
        if any(len(self.data.getlist(name)) != 1 for name in names | {"snapshot"}):
            raise ValidationError("Choose exactly one decision for each available action.")
        return cleaned


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
@transaction.atomic
def editor(request, business_id, membership_id):
    actor = User.objects.filter(
        pk=request.user.pk, is_active=True, is_superuser=False, is_staff=False,
    ).first()
    if actor is None:
        raise PermissionDenied
    business = lock_owned_business(actor, business_id)
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(
        pk=membership_id, business_entity=business, is_active=True,
        lifecycle_status="active", user__is_active=True,
        user__is_staff=False, user__is_superuser=False,
    ).first()
    if member is None or business_administration_role(member.user, business) is not None:
        raise PermissionDenied("Choose active operational personnel in this business.")
    if validated_personnel_membership(member.user).pk != member.pk:
        raise PermissionDenied("Invalid personnel scope.")

    editable = editable_capabilities(business.pk)
    previous = dict(member.capability_overrides.values_list("capability_id", "decision"))
    visible = {key: value for key, value in previous.items() if key in editable}
    appointments = list(PersonnelPositionAssignment.objects.filter(
        membership=member, ended_at__isnull=True, position__is_active=True,
        position__business_entity=business,
    ).filter(
        Q(unit__isnull=True) | Q(unit__business_entity=business, unit__is_active=True)
    )[:2])
    position = appointments[0].position if len(appointments) == 1 else None
    inherited = set(position.capability_grants.filter(
        is_active=True, capability_id__in=editable,
    ).values_list("capability_id", flat=True)) if position else set()

    snapshot = {
        "actor": actor.pk, "business": business.pk, "membership": member.pk,
        "position": position.pk if position else None,
        "appointment": appointments[0].pk if position else None,
        "inherited": sorted(inherited), "editable": sorted(editable),
        "overrides": [[key, value] for key, value in sorted(visible.items())],
    }
    groups = {}
    rows = []
    for capability in ResourceCapability.objects.filter(pk__in=editable).select_related(
        "resource", "action",
    ).order_by("resource__module_id", "resource__name", "resource_id", "action__code"):
        row = {
            "id": capability.pk, "resource": capability.resource.name,
            "inherited": capability.pk in inherited if position else None,
            "decision": visible.get(capability.pk, "inherit"),
            **describe_capability(capability),
        }
        groups.setdefault(capability.resource.module_id, []).append(row)
        rows.append(row)

    form = PersonnelActionForm(
        request.POST if request.method == "POST" else None,
        snapshot=snapshot, rows=rows,
    )
    if request.method == "POST" and form.is_valid():
        overrides = {
            key: form.cleaned_data[name] for key, name in form.action_fields.items()
            if form.cleaned_data[name] != "inherit"
        }
        try:
            replace_personnel_capability_overrides(
                actor=actor, business_id=business.pk, membership_id=member.pk,
                overrides=overrides, expected_overrides=visible, expected_editable=editable,
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, "Individual action exceptions updated.")
            return redirect("organization:personnel_actions", business.pk, member.pk)

    for row in rows:
        row["field"] = form[form.action_fields[row["id"]]]
    return render(request, "organization/personnel_action_editor.html", {
        "business_id": business.pk, "form": form,
        "editor": {
            "membership_id": member.pk, "business_name": business.registered_name,
            "user_name": member.user.get_full_name() or member.user.get_username(),
            "position_title": position.title if position else None,
            "groups": [
                {"module": module_title(key), "actions": actions}
                for key, actions in groups.items()
            ],
            "hidden_grant_count": len(set(previous) - editable),
            "legacy_override_count": member.permission_overrides.count(),
        },
    })
