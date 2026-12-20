"""Allowlisted mail formatting and private files for authorized messages."""
import uuid
from urllib.parse import urlsplit

import nh3
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.db import transaction
from django.http import FileResponse, Http404

from .chat_files import MB, validate_files
from .models import MailAttachment


def link_attribute(tag, name, value):
    if tag == "a" and name == "href":
        try:
            url = urlsplit(value)
            if url.scheme in {"http", "https"} and url.hostname and not url.username:
                return value
        except ValueError:
            pass
    return None


def sanitize(value):
    return nh3.clean(
        value, tags={"p", "div", "br", "b", "strong", "i", "em", "u", "s", "strike",
                     "ol", "ul", "li", "blockquote", "a", "h2", "h3"},
        attributes={"a": {"href"}}, attribute_filter=link_attribute,
        url_schemes={"https", "http"}, link_rel="noopener noreferrer nofollow",
    )


def quoted_message(source, mode):
    from django.utils.html import format_html
    from django.utils.safestring import mark_safe
    from .templatetags.ui import mail_text

    prefix = "Re:" if mode == "reply" else "Fwd:"
    subject = source.subject
    if not subject.lower().startswith(prefix.lower()):
        subject = f"{prefix} {subject}"
    stamp = source.sent_at.isoformat(timespec="minutes") if source.sent_at else ""
    heading = "Original message" if mode == "reply" else "Forwarded message"
    byline = f"{heading} · {source.sender.display_name} · {stamp}"
    # Include only the message and sender. No original recipient metadata.
    body = mark_safe(sanitize(source.rich_body)) if source.rich_body else mail_text(source.body)
    quote = format_html("<p><br></p><blockquote><p><strong>{}</strong></p>{}</blockquote>", byline, body)
    return dict(subject=subject[:180], style=source.style,
                body=f"\n\n{byline}\n{source.body}", rich_body=str(quote))


def validate_attachments(mail, request, forwarded=()):
    existing = list(mail.attachments.all()) if mail.pk else []
    remove = set(request.POST.getlist("remove_file"))
    kept = [item for item in existing if str(item.pk) not in remove]
    kept.extend(forwarded)
    uploads = request.FILES.getlist("attachments")
    if len(kept) + len(uploads) > 5 or sum(f.size for f in kept + uploads) > 25 * MB:
        raise ValidationError("Attach up to five files totaling at most 25 MB.")
    return [item for item in existing if item not in kept], validate_files(uploads)


def open_copies(files, stack):
    storage = FileSystemStorage(location=settings.PRIVATE_MAIL_ROOT)
    copies = []
    for item in files:
        try:
            stream = stack.enter_context(storage.open(item.storage_key, "rb"))
        except FileNotFoundError:
            raise ValidationError("An original file is unavailable. Uncheck it to continue.")
        copies.append((stream, item.filename, item.media_type))
    return copies


def save_attachments(mail, removed, uploads):
    storage = FileSystemStorage(location=settings.PRIVATE_MAIL_ROOT)
    saved = []
    try:
        for item in removed:
            item.delete()
            transaction.on_commit(lambda key=item.storage_key: storage.delete(key), robust=True)
        for upload, filename, mime in uploads:
            key = storage.save(uuid.uuid4().hex, upload)
            saved.append(key)
            MailAttachment.objects.create(mail=mail, storage_key=key, filename=filename,
                                          media_type=mime, size=upload.size)
    except Exception:
        for key in saved:
            storage.delete(key)
        raise


def download(item):
    storage = FileSystemStorage(location=settings.PRIVATE_MAIL_ROOT)
    try:
        stream = storage.open(item.storage_key)
    except FileNotFoundError:
        raise Http404
    response = FileResponse(stream, as_attachment=True, filename=item.filename,
                            content_type="application/octet-stream")
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox"
    return response
