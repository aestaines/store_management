"""Tenant-scoped preview and pending-only import; never activates identities."""
from collections import Counter

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.stores.models import Store
from .employee_ids import validate_new_employee_id
from .models import BusinessEntityStaffMembership, User
from .staff_access import _authorized_entity
from .staff_branch_access import assign_staff_branch
from .staff_onboarding import provision_staff_account


def _identity_keys(row):
    return (row["employee_id"].strip().upper(),
            User.normalize_username(row["username"].strip()).casefold(),
            row["email"].strip().lower())


def _validate(entity, row):
    employee_id = validate_new_employee_id(entity, row["employee_id"])
    roles = {value.casefold(): value for value, _ in BusinessEntityStaffMembership._meta.get_field("role").choices}
    roles["user"] = BusinessEntityStaffMembership.PERSONNEL
    # Accept legacy spreadsheets without importing their permission defaults.
    if row.get("role") and row["role"].casefold() not in roles:
        raise ValidationError("Choose a permitted staff role.")
    role = BusinessEntityStaffMembership.PERSONNEL
    username = User.normalize_username(row["username"].strip())
    email = row["email"].strip().lower()
    target = User(username=username, email=email, first_name=row["first_name"],
                  last_name=row["last_name"], is_active=False)
    target.set_unusable_password()
    target.full_clean(validate_unique=False, validate_constraints=False)
    if User.objects.filter(username__iexact=username).exists() or User.objects.filter(email__iexact=email).exists():
        raise ValidationError("An account with these details cannot be provisioned.")
    codes = [code.strip().casefold() for code in row["branch_codes"].split(";") if code.strip()]
    primary = row["primary_branch"].strip().casefold()
    if not codes or len(codes) != len(set(codes)) or primary not in codes:
        raise ValidationError("Provide distinct branch codes and one primary branch from that list.")
    branches = {branch.code.casefold(): branch for branch in Store.objects.filter(
        business_entity=entity, is_active=True)}
    if any(code not in branches for code in codes):
        raise ValidationError("One or more branch codes are unavailable in this business.")
    return dict(employee_id=employee_id, username=username, email=email,
                first_name=row["first_name"], last_name=row["last_name"], role=role), [branches[code] for code in codes], branches[primary]


def _preview(entity, rows):
    counts = [Counter(keys) for keys in zip(*[_identity_keys(row) for row in rows])]
    results = []
    for row in rows:
        try:
            if any(counts[i][key] > 1 for i, key in enumerate(_identity_keys(row))):
                raise ValidationError("Duplicate employee ID, username or email in this file.")
            _validate(entity, row)
        except ValidationError as exc:
            results.append(dict(row=row, valid=False, errors=exc.messages))
        else:
            results.append(dict(row=row, valid=True, errors=[]))
    return results


@transaction.atomic
def preview_personnel(*, actor, business_entity, rows):
    entity = _authorized_entity(actor, business_entity)
    _authorized_entity(actor, entity, "staff_access.manage")
    return _preview(entity, rows)


@transaction.atomic
def import_personnel(*, actor, business_entity, rows):
    entity = _authorized_entity(actor, business_entity)
    _authorized_entity(actor, entity, "staff_access.manage")
    results = _preview(entity, rows)
    for result in results:
        if not result["valid"]:
            continue
        try:
            with transaction.atomic():
                data, branches, primary = _validate(entity, result["row"])
                member = provision_staff_account(actor=actor, business_entity=entity, **data)
                for branch in branches:
                    assign_staff_branch(actor=actor, business_entity=entity, user=member.user,
                                        store=branch, make_primary=branch.pk == primary.pk)
        except ValidationError as exc:
            result.update(valid=False, errors=exc.messages)
        else:
            result["membership_id"] = member.pk
    return results
