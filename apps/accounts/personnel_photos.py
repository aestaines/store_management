"""Private, normalized personnel portraits."""
from io import BytesIO
from PIL import Image, ImageOps, UnidentifiedImageError
from django.core.exceptions import ValidationError
from django.db import transaction
from apps.audit_logs.services import Action, record
from .models import BusinessEntityStaffMembership, PersonnelPhoto
from .staff_access import _authorized_entity


def normalize_photo(upload):
    if upload.size > 2 * 1024 * 1024:
        raise ValidationError("Photo must not exceed 2 MB.")
    try:
        with Image.open(upload) as image:
            if image.format not in ("JPEG", "PNG", "WEBP") or image.width * image.height > 16_000_000:
                raise ValidationError("Choose a JPEG, PNG or WebP photo of at most 16 megapixels.")
            if getattr(image, "is_animated", False):
                raise ValidationError("Animated photos are not supported.")
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((800, 800))
            output = BytesIO()
            image.save(output, format="JPEG", quality=85)
            return output.getvalue()
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValidationError("Invalid photo.") from exc


@transaction.atomic
def update_photo(*, actor, membership, content=None, remove=False):
    entity = _authorized_entity(actor, membership.business_entity)
    membership = BusinessEntityStaffMembership.objects.select_for_update().get(pk=membership.pk, business_entity=entity)
    existing = PersonnelPhoto.objects.filter(membership=membership)
    had_photo = existing.exists()
    if remove:
        if not had_photo:
            return
        existing.delete()
    elif content is not None:
        PersonnelPhoto.objects.update_or_create(membership=membership, defaults={"content": content})
    else:
        return
    record(Action.UPDATE, "accounts", user=actor, instance=membership,
           old={"has_photo": had_photo}, new={"has_photo": not remove},
           message="Personnel photo removed." if remove else "Personnel photo uploaded or replaced.")


@transaction.atomic
def update_own_photo(*, actor, upload=None, remove=False):
    from django.core.exceptions import PermissionDenied
    from .models import User
    from apps.stores.models import BusinessEntity
    candidates = BusinessEntityStaffMembership.objects.filter(
        user=actor, is_active=True, lifecycle_status="active", business_entity__is_active=True)
    selected = list(candidates[:2])
    if not selected and not BusinessEntityStaffMembership.objects.filter(user=actor).exists():
        from .models import AccountProfilePhoto
        target = User.objects.select_for_update().get(pk=actor.pk)
        if not target.is_active or BusinessEntityStaffMembership.objects.filter(user=target).exists():
            raise PermissionDenied
        if bool(upload) == bool(remove):
            raise ValidationError("Choose a photo or remove the existing photo.")
        existing = AccountProfilePhoto.objects.filter(user=target)
        had_photo = existing.exists()
        if remove:
            existing.delete()
        else:
            AccountProfilePhoto.objects.update_or_create(user=target, defaults={"content": normalize_photo(upload)})
        record(Action.UPDATE, "accounts", user=target, instance=target,
               old={"has_photo": had_photo}, new={"has_photo": not remove},
               message="Account profile photo updated.")
        return
    if len(selected) != 1:
        raise PermissionDenied
    candidate = selected[0]
    if not BusinessEntity.objects.select_for_update().filter(pk=candidate.business_entity_id, is_active=True).exists():
        raise PermissionDenied
    member = BusinessEntityStaffMembership.objects.select_for_update().filter(pk=candidate.pk).first()
    if member is None:
        raise PermissionDenied
    target = User.objects.select_for_update().get(pk=actor.pk)
    if not target.is_active or not member.is_active or member.lifecycle_status != "active" or member.user_id != target.pk:
        raise PermissionDenied
    if bool(upload) == bool(remove):
        raise ValidationError("Choose a photo or remove the existing photo.")
    existing = PersonnelPhoto.objects.filter(membership=member)
    had_photo = existing.exists()
    if remove:
        existing.delete()
    else:
        PersonnelPhoto.objects.update_or_create(membership=member, defaults={"content": normalize_photo(upload)})
    record(Action.UPDATE, "accounts", user=target, instance=member,
           old={"has_photo": had_photo}, new={"has_photo": not remove},
           message="Personal profile photo removed." if remove else "Personal profile photo updated.")
