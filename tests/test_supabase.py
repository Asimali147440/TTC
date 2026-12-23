import base64
import json
import tempfile
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.core.management.commands.check_database import Command
from apps.core.supabase import protect_tables
from apps.core.supabase_storage import StorageUnavailable, upload_local_documents
from apps.core.transfer import export_bundle, import_bundle
from apps.documents.models import ClientDocument
from config.database import database_from_url
from config.supabase_keys import read_supabase_keys
from tests.helpers import BaseTestCase

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
POOLER = "postgresql://postgres.abcref:[YOUR-PASSWORD]@aws-0-eu-central-1.pooler.supabase.com:5432/postgres"


class DatabaseUrlTests(SimpleTestCase):
    def test_supabase_string_with_password_in_its_own_slot(self):
        db = database_from_url(POOLER, password="p@ss/w#rd%41?")
        self.assertEqual(db["PASSWORD"], "p@ss/w#rd%41?")
        self.assertEqual(db["USER"], "postgres.abcref")
        self.assertEqual(db["HOST"], "aws-0-eu-central-1.pooler.supabase.com")
        self.assertEqual((db["PORT"], db["NAME"]), (5432, "postgres"))
        self.assertEqual(db["OPTIONS"], {"sslmode": "require"})
        self.assertFalse(db["DISABLE_SERVER_SIDE_CURSORS"])

    def test_encoded_password_inside_url_is_decoded(self):
        self.assertEqual(database_from_url("postgresql://u:a%40b@localhost/x")["PASSWORD"], "a@b")

    def test_transaction_pooler_disables_server_side_cursors(self):
        db = database_from_url(POOLER.replace(":5432", ":6543"), password="x")
        self.assertTrue(db["DISABLE_SERVER_SIDE_CURSORS"])

    def test_missing_password_and_wrong_value_are_explained(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "SUPABASE_DB_PASSWORD"):
            database_from_url(POOLER)
        with self.assertRaisesMessage(ImproperlyConfigured, "not the project URL"):
            database_from_url("https://abcref.supabase.co", password="x")

    def test_connection_hints(self):
        self.assertIn("password is wrong", Command.hint("password authentication failed for user", "x"))
        self.assertIn("Session pooler", Command.hint("network is unreachable", "db.abc.supabase.co"))


@skipUnless(connection.vendor == "postgresql", "needs PostgreSQL")
class DataApiProtectionTests(TestCase):
    def test_api_roles_lose_access_and_the_app_keeps_it(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_roles WHERE rolname = 'anon'")
            if not cursor.fetchone()[0]:
                self.skipTest("not a Supabase-style database")
            cursor.execute("GRANT ALL ON clients_client TO anon")
        self.assertEqual(protect_tables(), ["clients_client"])
        self.assertEqual(protect_tables(), [])
        with connection.cursor() as cursor:
            cursor.execute("SELECT has_table_privilege('anon', 'clients_client', 'SELECT')")
            self.assertFalse(cursor.fetchone()[0])
            cursor.execute("SELECT count(*) FROM clients_client")


class SupabaseKeyTests(SimpleTestCase):
    URL = "https://abcref.supabase.co"

    @staticmethod
    def legacy(role):
        body = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode().rstrip("=")
        return f"eyJhbGciOiJIUzI1NiJ9.{body}.sig"

    def test_accepted_values(self):
        self.assertEqual(read_supabase_keys("", ""), ("", ""))
        self.assertEqual(read_supabase_keys(self.URL + "/", " sb_secret_x "), (self.URL, "sb_secret_x"))
        self.assertEqual(read_supabase_keys(self.URL, self.legacy("service_role"))[0], self.URL)

    def test_mistakes_are_explained(self):
        for url, key, words in [
            (self.URL, "", "both"),
            (self.URL, "sb_publishable_x", "not the Publishable"),
            (self.URL, self.legacy("anon"), "not the Publishable"),
            ("http://abcref.supabase.co", "sb_secret_x", "must look like"),
            (self.URL + "/rest/v1", "sb_secret_x", "must look like"),
        ]:
            with self.subTest(url=url, key=key[:14]), self.assertRaisesMessage(ImproperlyConfigured, words):
                read_supabase_keys(url, key)


class FakeSupabase(BaseHTTPRequestHandler):
    """The few Storage endpoints Trackwise uses, answering the way Supabase does."""

    def log_message(self, *args):
        pass

    def reply(self, status, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def not_found(self):
        self.reply(400, {"statusCode": "404", "error": "not_found", "message": "Object not found"})

    def handle_any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path = self.path.split("?")[0].removeprefix("/storage/v1/")
        files, buckets = self.server.files, self.server.buckets
        if self.headers.get("apikey") != "sb_secret_test":
            return self.reply(400, {"statusCode": "403", "error": "Unauthorized", "message": "Invalid key"})
        if path == "bucket":
            new = json.loads(body)
            buckets[new["id"]] = new["public"]
            return self.reply(200, {"name": new["id"]})
        if path.startswith("bucket/"):
            name = path.removeprefix("bucket/")
            if name not in buckets:
                return self.not_found()
            return self.reply(200, {"id": name, "name": name, "owner": "", "public": buckets[name],
                                    "created_at": "2026-12-23T00:00:00Z", "updated_at": "2026-12-23T00:00:00Z",
                                    "file_size_limit": None, "allowed_mime_types": None})
        info = path.startswith("object/info/")
        bucket, _, name = path.removeprefix("object/info/").removeprefix("object/").partition("/")
        if bucket not in buckets:
            return self.not_found()
        if self.command == "DELETE":
            for prefix in json.loads(body)["prefixes"]:
                files.pop(prefix, None)
            return self.reply(200, [])
        if self.command == "POST":
            message = BytesParser(policy=policy.HTTP).parsebytes(
                b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body)
            part = next(p for p in message.iter_parts() if p.get_filename())
            files[name] = part.get_payload(decode=True)
            return self.reply(200, {"Id": "1", "Key": f"{bucket}/{name}"})
        if name not in files:
            return self.not_found()
        self.reply(200, {"name": name, "size": len(files[name])} if info else files[name])

    do_GET = do_POST = do_DELETE = handle_any


class SupabaseStorageTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeSupabase)
        self.server.files, self.server.buckets = {}, {}
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        override = override_settings(
            SUPABASE_URL=f"http://127.0.0.1:{self.server.server_port}", SUPABASE_SECRET_KEY="sb_secret_test",
            SUPABASE_BUCKET="client-documents", MEDIA_ROOT=self.media.name,
            STORAGES={**settings.STORAGES, "default": {"BACKEND": "apps.core.supabase_storage.SupabaseStorage"}})
        override.enable()
        self.addCleanup(override.disable)

    def upload(self, content=PDF):
        return self.client.post(reverse("documents:upload"), {
            "client": self.c3.pk, "title": "Licence", "category": "Trade License", "financial_year": "FY 2026",
            "document_file": SimpleUploadedFile("licence.pdf", content, "application/pdf")})

    def test_bucket_is_created_private_and_a_public_one_is_refused(self):
        self.assertTrue(default_storage.ensure_bucket())
        self.assertEqual(self.server.buckets, {"client-documents": False})
        self.assertFalse(default_storage.ensure_bucket())
        self.server.buckets["client-documents"] = True
        with self.assertRaisesMessage(StorageUnavailable, "PUBLIC"):
            default_storage.ensure_bucket()

    def test_upload_and_download_through_the_app(self):
        default_storage.ensure_bucket()
        self.login(self.partner)
        self.assertRedirects(self.upload(), reverse("documents:list"))
        doc = ClientDocument.objects.get()
        self.assertEqual(self.server.files, {doc.document_file.name: PDF})
        self.assertEqual(list(Path(self.media.name).rglob("*")), [])
        response = self.client.get(reverse("documents:download", args=[doc.pk]))
        self.assertEqual(b"".join(response.streaming_content), PDF)
        self.server.files.clear()
        self.assertEqual(self.client.get(reverse("documents:download", args=[doc.pk])).status_code, 404)

    def test_failed_upload_leaves_no_record(self):
        self.login(self.partner)  # no bucket yet
        with self.assertLogs("apps.documents.views", "ERROR"):
            response = self.upload()
        self.assertRedirects(response, reverse("documents:list"))
        self.assertFalse(ClientDocument.objects.exists())

    def test_local_documents_are_copied_once(self):
        default_storage.ensure_bucket()
        name = "client_vault/1/a.pdf"
        ClientDocument.objects.create(client=self.c3, title="Old", document_file=name)
        path = Path(self.media.name) / name
        path.parent.mkdir(parents=True)
        path.write_bytes(PDF)
        self.assertEqual(upload_local_documents(self.media.name), (1, []))
        self.assertEqual(upload_local_documents(self.media.name), (0, []))
        self.assertEqual(self.server.files, {name: PDF})

    def test_export_and_import_use_supabase_storage(self):
        default_storage.ensure_bucket()
        name = "client_vault/1/a.pdf"
        default_storage.put(name, PDF)
        ClientDocument.objects.create(client=self.c3, title="Old", document_file=name)
        bundle = Path(self.media.name) / "x.zip"
        self.assertEqual([f["path"] for f in export_bundle(bundle)["files"]], [name])
        self.server.files.clear()
        import_bundle(bundle, require_empty=False)
        self.assertEqual(self.server.files, {name: PDF})
