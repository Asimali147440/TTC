import os

from django.conf import settings
from django.core.exceptions import ValidationError

# First bytes of each allowed file type. A file must start with the signature
# of its extension, so a renamed .exe or .html cannot be uploaded as a .pdf.
SIGNATURES = {
    "pdf": [b"%PDF-"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "xlsx": [b"PK\x03\x04"],
    "docx": [b"PK\x03\x04"],
}


def validate_document_upload(uploaded):
    name = os.path.basename(uploaded.name or "")
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    allowed = settings.DOCUMENT_ALLOWED_EXTENSIONS
    if ext not in allowed:
        raise ValidationError(f"File type .{ext or '?'} is not allowed. Allowed: {', '.join(allowed)}.")
    max_bytes = settings.DOCUMENT_MAX_UPLOAD_MB * 1024 * 1024
    if uploaded.size > max_bytes:
        raise ValidationError(f"File is larger than {settings.DOCUMENT_MAX_UPLOAD_MB} MB.")
    if uploaded.size == 0:
        raise ValidationError("The file is empty.")
    head = uploaded.read(16)
    uploaded.seek(0)
    if ext == "csv":
        if b"\x00" in head or head.lstrip().startswith(b"<"):
            raise ValidationError("This does not look like a CSV file.")
        return
    if not any(head.startswith(sig) for sig in SIGNATURES[ext]):
        raise ValidationError(f"The file content does not match a .{ext} file.")
