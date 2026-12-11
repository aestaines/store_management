import os

from django.conf import settings
from django.core.exceptions import ValidationError

ALLOWED = {".pdf": (b"%PDF",), ".png": (b"\x89PNG",), ".jpg": (b"\xff\xd8",), ".jpeg": (b"\xff\xd8",)}


def validate_receipt(upload):
    """Accept only PDF, PNG or JPEG files up to the size limit, checking the file's real content."""
    ext = os.path.splitext(upload.name)[1].lower()
    if ext not in ALLOWED:
        raise ValidationError("Attach a PDF, PNG or JPG file.")
    if upload.size > settings.UPLOAD_MAX_BYTES:
        raise ValidationError("The file is larger than 5 MB.")
    head = upload.read(8)
    upload.seek(0)
    if not any(head.startswith(sig) for sig in ALLOWED[ext]):
        raise ValidationError("The file content does not match its type.")
