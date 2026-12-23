"""Stores uploaded documents in a PRIVATE Supabase Storage bucket.

Used when SUPABASE_URL and SUPABASE_SECRET_KEY are set (config/settings.py). The secret key stays on the
server: browsers never talk to Supabase, and every download still goes through Trackwise's own
login, permission and audit checks.
"""
import mimetypes
import threading

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.core.files.storage import Storage, default_storage
from django.utils._os import safe_join


class StorageUnavailable(OSError):
    """Supabase Storage could not be reached or refused the request."""


class SupabaseStorage(Storage):
    def __init__(self):
        self._local = threading.local()

    @property
    def client(self):
        if not hasattr(self._local, "client"):
            from supabase import create_client

            self._local.client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SECRET_KEY)
        return self._local.client.storage

    @property
    def bucket(self):
        return self.client.from_(settings.SUPABASE_BUCKET)

    def _call(self, action):
        """Run a Storage request; a missing file is FileNotFoundError, anything else StorageUnavailable."""
        from httpx import HTTPError
        from storage3.exceptions import StorageApiError

        try:
            return action()
        except StorageApiError as exc:
            if str(exc.status) == "404":
                raise FileNotFoundError(exc.message) from exc
            raise StorageUnavailable(f"Supabase Storage: {exc.message}") from exc
        except HTTPError as exc:
            raise StorageUnavailable(f"Supabase Storage could not be reached ({type(exc).__name__}).") from exc

    def ensure_bucket(self):
        """Create the private bucket if it is missing. Returns True if it was created."""
        try:
            bucket = self._call(lambda: self.client.get_bucket(settings.SUPABASE_BUCKET))
        except FileNotFoundError:
            self._call(lambda: self.client.create_bucket(settings.SUPABASE_BUCKET, options={"public": False}))
            return True
        if bucket.public:
            raise StorageUnavailable(
                f"The Supabase bucket '{settings.SUPABASE_BUCKET}' is PUBLIC. Make it private in Supabase > Storage "
                "before storing client documents."
            )
        return False

    def put(self, name, data, replace=False):
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        options = {"content-type": content_type, "upsert": "true" if replace else "false"}
        try:
            self._call(lambda: self.bucket.upload(name, data, options))
        except FileNotFoundError as exc:
            raise StorageUnavailable(f"The Supabase bucket '{settings.SUPABASE_BUCKET}' does not exist. "
                                     "Run: python manage.py check_database") from exc

    def _save(self, name, content):
        content.seek(0)
        self.put(name, content.read())
        return name

    def _open(self, name, mode="rb"):
        return ContentFile(self._call(lambda: self.bucket.download(name)), name=name)

    def exists(self, name):
        try:
            self._call(lambda: self.bucket.info(name))
        except FileNotFoundError:
            return False
        return True

    def size(self, name):
        return self._call(lambda: self.bucket.info(name))["size"]

    def delete(self, name):
        self._call(lambda: self.bucket.remove([name]))

    def url(self, name):
        raise ValueError("Client documents are private and have no public address.")


def documents_in_supabase():
    return bool(settings.SUPABASE_URL)


def stored_file_names():
    """Every uploaded file the database refers to."""
    from apps.accounts.models import UserProfile
    from apps.documents.models import ClientDocument

    names = [*ClientDocument.objects.values_list("document_file", flat=True),
             *UserProfile.objects.values_list("avatar", flat=True)]
    return [name for name in names if name]


def upload_local_documents(media_root):
    """Copy documents the database knows about from the local folder to Supabase. Returns (copied, missing)."""
    copied, missing = 0, []
    for name in stored_file_names():
        if default_storage.exists(name):
            continue
        try:
            with open(safe_join(media_root, name), "rb") as handle:
                default_storage.put(name, handle.read())
            copied += 1
        except (FileNotFoundError, SuspiciousFileOperation):
            missing.append(name)
    return copied, missing
