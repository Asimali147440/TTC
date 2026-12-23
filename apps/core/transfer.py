"""Move a whole Trackwise installation (for example the Windows PC version) to a web server.

export_bundle() writes one .zip: every record as Django XML (full-precision timestamps, so the
audit-log hash chain still verifies), every client document, and a manifest with SHA-256 checksums.
import_bundle() loads it into a NEW, empty installation inside one transaction, then copies the
documents. Two-factor devices are left out unless asked for: people set them up again on the server.
"""
import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.utils._os import safe_join
from django.core.files.storage import default_storage
from django.utils import timezone

from apps.core.supabase_storage import StorageUnavailable, documents_in_supabase, stored_file_names

FORMAT_VERSION = 1
EXCLUDE = ["contenttypes", "auth.permission", "admin.logentry", "sessions", "axes"]
TWO_FACTOR_APPS = ["otp_totp", "otp_static"]
MAX_UNCOMPRESSED = 20 * 1024 ** 3  # 20 GB: refuse zip bombs


class TransferError(Exception):
    pass


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_documents(target_root):
    """Bring every stored document from Supabase Storage into a temporary folder for the export."""
    for name in stored_file_names():
        target = Path(safe_join(target_root, name))
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with default_storage.open(name) as src:
                target.write_bytes(src.read())
        except FileNotFoundError:
            continue


def _counts():
    from apps.billing.models import Invoice
    from apps.clients.models import Client
    from apps.documents.models import ClientDocument

    from apps.accounts.models import AuditLog, User

    return {"users": User.objects.count(), "clients": Client.objects.count(), "invoices": Invoice.objects.count(),
            "documents": ClientDocument.objects.count(), "audit_entries": AuditLog.objects.count()}


def export_bundle(output_path, include_two_factor=False):
    """Write the export zip. Returns the manifest dict."""
    from apps.app_version import VERSION

    output_path = Path(output_path)
    media_root = Path(settings.MEDIA_ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        data_path = Path(tmp) / "data.xml"
        exclude = EXCLUDE + ([] if include_two_factor else TWO_FACTOR_APPS)
        call_command("dumpdata", natural_foreign=True, exclude=exclude, format="xml", output=str(data_path),
                     verbosity=0)
        files = []
        if documents_in_supabase():
            media_root = Path(tmp) / "media"
            _download_documents(media_root)
        if media_root.exists():
            for path in sorted(media_root.rglob("*")):
                if path.is_file():
                    files.append({"path": path.relative_to(media_root).as_posix(), "size": path.stat().st_size,
                                  "sha256": _sha256(path)})
        manifest = {
            "format": FORMAT_VERSION, "app_version": VERSION, "created_at": timezone.now().isoformat(),
            "data_sha256": _sha256(data_path), "two_factor_included": include_two_factor,
            "counts": _counts(), "files": files,
        }
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as bundle:
            bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
            bundle.write(data_path, "data.xml")
            for item in files:
                bundle.write(media_root / item["path"], f"media/{item['path']}")
    return manifest


def site_is_empty():
    """True for a new installation: no business records, at most a few users and no documents."""
    from apps.billing.models import Invoice
    from apps.clients.models import Client
    from apps.documents.models import ClientDocument

    from apps.accounts.models import User

    return (not Client.objects.exists() and not Invoice.objects.exists() and not ClientDocument.objects.exists()
            and User.objects.count() <= 3)


def _safe_member(name):
    """media/<relative path> with no absolute paths, drive letters or '..'."""
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or ":" in name or "\\" in name:
        return None
    if len(path.parts) < 2 or path.parts[0] != "media":
        return None
    return PurePosixPath(*path.parts[1:])


def read_manifest(bundle_path):
    try:
        with zipfile.ZipFile(bundle_path) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise TransferError("This is not a Trackwise export file.") from exc
    if manifest.get("format") != FORMAT_VERSION:
        raise TransferError("This export was made by a different Trackwise version. Upgrade both to the same version.")
    return manifest


def import_bundle(bundle_path, require_empty=True):
    """Replace this (empty) installation with the export. Returns the manifest."""
    from apps.app_version import VERSION

    manifest = read_manifest(bundle_path)
    if manifest.get("app_version") != VERSION:
        raise TransferError(f"The export is from version {manifest.get('app_version')}; this server runs {VERSION}. "
                            "Install the same version on both first.")
    if require_empty and not site_is_empty():
        raise TransferError("This server already holds client records. Import works only on a new, empty installation.")

    media_root = Path(settings.MEDIA_ROOT)
    with zipfile.ZipFile(bundle_path) as bundle, tempfile.TemporaryDirectory() as tmp:
        total = sum(info.file_size for info in bundle.infolist())
        if total > MAX_UNCOMPRESSED:
            raise TransferError("The export is larger than 20 GB when unpacked.")
        expected = {f["path"]: f for f in manifest.get("files", [])}
        members = {}
        for info in bundle.infolist():
            if info.filename in ("manifest.json", "data.xml") or info.is_dir():
                continue
            rel = _safe_member(info.filename)
            if rel is None or rel.as_posix() not in expected:
                raise TransferError(f"Unexpected file in the export: {info.filename[:100]}")
            members[rel.as_posix()] = info

        data_path = Path(tmp) / "data.xml"
        with bundle.open("data.xml") as src, open(data_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
        if _sha256(data_path) != manifest["data_sha256"]:
            raise TransferError("The export file is damaged (data checksum does not match).")

        # Unpack documents to a staging folder and check every checksum before touching the database.
        staging = Path(tmp) / "media"
        for rel, info in members.items():
            target = staging / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if _sha256(target) != expected[rel]["sha256"]:
                raise TransferError(f"Document damaged in the export: {rel}")
        missing = set(expected) - set(members)
        if missing:
            raise TransferError(f"{len(missing)} document(s) listed in the export are missing from it.")

        if documents_in_supabase():
            # First, so that a failed upload leaves the database untouched and the import can be repeated.
            try:
                for rel in members:
                    default_storage.put(rel, (staging / rel).read_bytes(), replace=True)
            except StorageUnavailable as exc:
                raise TransferError(f"The documents could not be uploaded. Nothing was imported. {exc}") from exc

        with transaction.atomic():
            empty_database()
            call_command("loaddata", str(data_path), verbosity=0)
            _check_audit_chain()

        for rel in [] if documents_in_supabase() else members:
            target = media_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / rel, target)
            os.chmod(target, 0o640)

    from apps.accounts.models import AuditLog
    from apps.core.audit import log_event

    log_event(None, AuditLog.Action.SYSTEM_IMPORTED, "System", "",
              f"Installation imported from an export made {manifest.get('created_at', '')[:19]} "
              f"(data sha256 {manifest['data_sha256'][:16]}…): {manifest.get('counts')}.")
    return manifest


def empty_database():
    """Remove every row (flush). On PostgreSQL, settle deferred foreign-key checks first, because
    TRUNCATE refuses to run while any are pending in the transaction, then defer them again for loading."""
    from django.db import connection

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    call_command("flush", interactive=False, verbosity=0)
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def _check_audit_chain():
    from django.core.management.base import CommandError

    try:
        call_command("verify_audit_log", stdout=open(os.devnull, "w"))
    except CommandError as exc:
        raise TransferError(f"The audit log in the export does not verify ({exc}). Nothing was imported.") from exc
