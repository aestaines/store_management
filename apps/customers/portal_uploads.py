"""Private, bounded uploads; storefront images are sanitized, evidence is attachment-only."""
from io import BytesIO
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.http import FileResponse, Http404
from PIL import Image, ImageOps


MAX_BYTES = 10 * 1024 * 1024


def storage():
    return FileSystemStorage(location=settings.PRIVATE_CUSTOMER_UPLOAD_ROOT)


def validated(upload, *, branding=False, allow_pdf=True):
    if not upload or not 0 < upload.size <= MAX_BYTES:
        raise ValidationError("Choose a file no larger than 10 MB.")
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValidationError("File is too large.")
    if allow_pdf and not branding and raw.startswith(b"%PDF-") and b"%%EOF" in raw[-2048:]:
        # PDF is never rendered inline. Treat as untrusted supporting evidence.
        return raw, "pdf"
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 25_000_000:
                raise ValueError
            image.load()
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image.thumbnail((1200, 1200) if branding else (2400, 2400))
            clean = Image.new("RGBA", image.size)
            clean.paste(image)
            out = BytesIO()
            clean.save(out, format="WEBP", quality=90)
            return out.getvalue(), "webp"
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError("Use a valid JPEG, PNG or WebP image" + ("." if branding or not allow_pdf else ", or a PDF document."))


def save(prefix, data, extension):
    return storage().save(f"{prefix}/{uuid4().hex}.{extension}", ContentFile(data))


def serve(key, prefix, *, attachment=False):
    if not key or not key.startswith(prefix + "/") or "/" in key[len(prefix)+1:] or ".." in key:
        raise Http404
    try:
        file = storage().open(key, "rb")
    except OSError:
        raise Http404
    suffix = key.rsplit(".", 1)[-1]
    response = FileResponse(file, content_type="application/pdf" if suffix == "pdf" else "image/webp",
                            as_attachment=attachment, filename=(({"order_payments": "payment-proof", "order_delivery": "delivery-proof"}.get(prefix, "credit-support")) + "." + suffix) if attachment else "storefront.webp")
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
