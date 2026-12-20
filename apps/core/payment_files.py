"""Validate administrator evidence before entering the payment transaction."""
from io import BytesIO
from pathlib import Path
from struct import error as StructError
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

import olefile
from PIL import Image, ImageOps
from django.core.exceptions import ValidationError
from django.utils.text import get_valid_filename

MB = 1024 * 1024
DOCUMENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
}


def payment_image(file):
    if file.size > 5 * MB:
        raise ValidationError("The file exceeds 5 MB.")
    try:
        with Image.open(file) as img:
            if img.format not in ("JPEG", "PNG", "WEBP") or img.width * img.height > 16000000:
                raise ValidationError("Choose a supported image up to 16 megapixels.")
            image = ImageOps.exif_transpose(img).convert("RGB")
            image.thumbnail((2400, 2400))
            output = BytesIO()
            image.save(output, "JPEG", quality=90)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValidationError("Select a valid payment image.")


def _document_matches(data, ext):
    if ext == ".pdf":
        return data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]
    try:
        if ext in (".doc", ".xls"):
            with olefile.OleFileIO(BytesIO(data)) as doc:
                streams = doc.listdir()
                if any(part.lower() in {"vba", "macros", "_vba_project_cur"} for path in streams for part in path):
                    return False
                return doc.exists("WordDocument") if ext == ".doc" else doc.exists("Workbook") or doc.exists("Book")
        with ZipFile(BytesIO(data)) as doc:
            files = doc.infolist()
            if len(files) > 2000 or sum(item.file_size for item in files) > 64 * MB:
                return False
            if any(item.flag_bits & 1 or item.filename.lower().endswith("vbaproject.bin") for item in files):
                return False
            part = "word/document.xml" if ext == ".docx" else "xl/workbook.xml"
            if doc.getinfo("[Content_Types].xml").file_size > MB:
                return False
            types = doc.read("[Content_Types].xml")
            return (b"macroEnabled" not in types and part.encode() in types
                    and doc.getinfo(part).file_size > 0 and doc.testzip() is None)
    except (OSError, ValueError, KeyError, BadZipFile, RuntimeError, StructError, CompressionError, EOFError):
        return False


def admin_attachments(files):
    uploads = files.getlist("attachments") + files.getlist("camera")
    if len(uploads) > 5 or sum(f.size for f in uploads) > 15 * MB:
        raise ValidationError("Attach up to five files totaling at most 15 MB.")
    results = []
    for file in uploads:
        if not 0 < file.size <= 5 * MB:
            raise ValidationError("Each attachment must be nonempty and at most 5 MB.")
        ext = Path(file.name).suffix.lower()
        if ext in DOCUMENT_TYPES:
            data = file.read()
            if not _document_matches(data, ext):
                raise ValidationError("Choose a valid PDF or an unencrypted Word or Excel document without macros.")
            media_type = DOCUMENT_TYPES[ext]
        elif ext in {".png", ".jpg", ".jpeg", ".webp"}:
            data, ext, media_type = payment_image(file), ".jpg", "image/jpeg"
        else:
            raise ValidationError("Supported attachments are JPEG, PNG, WebP, PDF, DOC, DOCX, XLS and XLSX.")
        name = get_valid_filename("payment-" + Path(file.name).stem)[:170] + ext
        results.append(dict(filename=name, media_type=media_type, content=data))
    return results
