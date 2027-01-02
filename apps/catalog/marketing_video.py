"""Private, product-level promotional video storage and bounded MP4 playback."""
import logging
import re
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils.cache import add_never_cache_headers

from apps.core.chat_files import video_container

MAX_BYTES = 25 * 1024 * 1024
KEY = re.compile(r"[0-9a-f]{32}\.mp4")
logger = logging.getLogger(__name__)


def storage():
    return FileSystemStorage(location=settings.PRIVATE_PRODUCT_VIDEO_ROOT)


def validate(upload):
    if (Path(upload.name).suffix.lower() != ".mp4" or not 0 < upload.size <= MAX_BYTES):
        raise ValidationError("Choose a nonempty MP4 video up to 25 MB.")
    try:
        if not video_container(upload):
            raise ValidationError("Choose an MP4 containing a video track, not audio or another file type.")
    except (OSError, ValueError):
        raise ValidationError("Choose a readable MP4 video.")
    finally:
        upload.seek(0)


def save_upload(upload):
    validate(upload)
    return storage().save(uuid4().hex + ".mp4", upload)


def discard(key):
    """Only delete generated keys, never a client-provided path."""
    if key and KEY.fullmatch(key):
        try:
            storage().delete(key)
        except OSError:
            logger.exception("Could not remove a product marketing video.")


def remove_after_commit(key, *, using=None):
    if key and KEY.fullmatch(key):
        def cleanup():
            from .models import Product
            if not Product.objects.using(using or "default").filter(marketing_video_key=key).exists():
                discard(key)
        transaction.on_commit(cleanup, using=using, robust=True)


class VideoRange:
    """Bounded iterator with a close hook for aborted streaming responses."""
    def __init__(self, file, start, length):
        self.file = file
        self.file.seek(start)
        self.remaining = length

    def __iter__(self):
        return self

    def __next__(self):
        if self.remaining <= 0:
            self.close()
            raise StopIteration
        block = self.file.read(min(self.remaining, 65536))
        if not block:
            self.close()
            raise StopIteration
        self.remaining -= len(block)
        return block

    def close(self):
        self.file.close()


def serve(request, key):
    """Call only after resolving the product and its live authorization."""
    if not key or not KEY.fullmatch(key):
        raise Http404
    backend = storage()
    try:
        size = backend.size(key)
        file = backend.open(key, "rb")
    except OSError:
        raise Http404
    if not 0 < size <= MAX_BYTES:
        file.close()
        raise Http404
    start, end, status = 0, size - 1, 200
    raw_range = request.headers.get("Range", "")
    if raw_range:
        match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", raw_range)
        if not match or not any(match.groups()):
            file.close()
            response = HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
            add_never_cache_headers(response)
            return response
        first, last = match.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(size - 1, int(last)) if first and last else size - 1
        if start > end:
            file.close()
            response = HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
            add_never_cache_headers(response)
            return response
        status = 206
    length = end - start + 1
    if request.method == "HEAD":
        file.close()
        response = HttpResponse(status=status, content_type="video/mp4")
    elif status == 206:
        response = StreamingHttpResponse(VideoRange(file, start, length), status=status, content_type="video/mp4")
    else:
        response = FileResponse(file, content_type="video/mp4")
    response["Content-Length"] = length
    if status == 206:
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    response["Accept-Ranges"] = "bytes"
    response["Content-Disposition"] = 'inline; filename="product-video.mp4"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    add_never_cache_headers(response)
    return response
