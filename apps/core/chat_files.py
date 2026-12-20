"""Private chat uploads. Clients never supply a storage path or response MIME type."""
import re
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils.http import content_disposition_header
from django.utils.text import get_valid_filename
from PIL import Image

from .models import ChatAttachment
from .payment_files import DOCUMENT_TYPES, MB, _document_matches

IMAGES = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".gif": "GIF"}
VIDEOS = {".mp4": "video/mp4", ".mov": "video/quicktime"}
TEXT = {".txt": "text/plain", ".csv": "text/csv"}
ACCEPT = ",".join((*IMAGES, *VIDEOS, *DOCUMENT_TYPES, *TEXT))


def boxes(file, start, end):
    """Walk bounded ISO media boxes, skipping large payloads without decoding."""
    for _ in range(4096):
        if start + 8 > end:
            return
        file.seek(start)
        size = int.from_bytes(file.read(4), "big") or end - start
        kind = file.read(4)
        if size == 1:
            size = int.from_bytes(file.read(8), "big")
        if not file.tell() <= start + size <= end:
            return
        yield kind, file.tell(), start + size
        start += size


def video_container(file):
    top = list(boxes(file, 0, file.size))
    if not top or top[0][0] != b"ftyp" or not any(k == b"mdat" and b > a for k, a, b in top):
        return False
    level = top
    for kind in (b"moov", b"trak", b"mdia"):
        level = [child for k, a, b in level if k == kind for child in boxes(file, a, b)]
    for kind, start, end in level:
        if kind == b"hdlr" and start + 12 <= end:
            file.seek(start + 8)
            if file.read(4) == b"vide":
                return True
    return False


def validate_files(files):
    if len(files) > 5 or sum(f.size for f in files) > 25 * MB:
        raise ValidationError("Attach up to five files totaling at most 25 MB.")
    results = []
    for f in files:
        ext = Path(f.name).suffix.lower()
        if not f.size or (ext not in VIDEOS and f.size > 10 * MB):
            raise ValidationError("Files must be nonempty. Images and documents are limited to 10 MB each.")
        mime = None
        try:
            if ext in IMAGES:
                with Image.open(f) as img:
                    if img.format == IMAGES[ext] and img.width * img.height <= 16000000:
                        img.load()
                        mime = Image.MIME[img.format]
            elif ext in VIDEOS and video_container(f):
                mime = VIDEOS[ext]
            elif ext in DOCUMENT_TYPES and _document_matches(f.read(), ext):
                mime = DOCUMENT_TYPES[ext]
            elif ext in TEXT and "\x00" not in f.read().decode("utf-8-sig"):
                mime = TEXT[ext]
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
            mime = None
        if not mime:
            raise ValidationError("Invalid or unsupported file. Use a valid image, MP4, MOV, PDF, Word, Excel, TXT or CSV.")
        f.seek(0)
        name = get_valid_filename("x" + Path(f.name).stem)[1:175] or "attachment"
        results.append((f, name + ext, mime))
    return results


def store_files(post, files):
    storage = FileSystemStorage(location=settings.PRIVATE_CHAT_ROOT)
    saved = []
    try:
        for f, name, mime in files:
            key = storage.save(uuid.uuid4().hex, f)
            saved.append(key)
            ChatAttachment.objects.create(post=post, storage_key=key, filename=name, media_type=mime, size=f.size)
    except Exception:
        for key in saved:
            storage.delete(key)
        raise


def chunks(file, start, length):
    with file:
        file.seek(start)
        while length:
            data = file.read(min(length, 65536))
            if not data:
                break
            length -= len(data)
            yield data


def serve(request, attachment):
    storage = FileSystemStorage(location=settings.PRIVATE_CHAT_ROOT)
    try:
        file = storage.open(attachment.storage_key, "rb")
    except FileNotFoundError:
        raise Http404
    download = attachment.kind not in ("image", "video") or "download" in request.GET
    size = attachment.size
    byte_range = request.headers.get("Range", "")
    if not download and byte_range:
        match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", byte_range)
        if not match or not any(match.groups()):
            file.close()
            return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
        first, last = match.groups()
        start = int(first) if first else max(0, size - int(last))
        end = min(size - 1, int(last)) if first and last else size - 1
        if start > end:
            file.close()
            return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
        response = StreamingHttpResponse(chunks(file, start, end - start + 1), status=206,
                                         content_type=attachment.media_type)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
        response["Content-Length"] = end - start + 1
    else:
        response = FileResponse(file, content_type=attachment.media_type)
    if not download:
        response["Accept-Ranges"] = "bytes"
    response["Content-Disposition"] = content_disposition_header(download, attachment.filename)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cross-Origin-Resource-Policy"] = "same-origin"
    return response
