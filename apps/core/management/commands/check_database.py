from django.core.management.base import BaseCommand, CommandError
from django.core.files.storage import default_storage
from django.db import OperationalError, connection

from apps.core.supabase_storage import StorageUnavailable, documents_in_supabase


class Command(BaseCommand):
    help = ("Test the database connection in .env and say in plain words what to fix. "
            "With API keys set, also creates the private document bucket if it is missing.")
    requires_system_checks = []

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            raise CommandError("DATABASE_URL is blank in .env, so Trackwise is still using the local database file. "
                               "Paste your Supabase connection string after DATABASE_URL= and save the file.")
        host = connection.settings_dict["HOST"]
        try:
            with connection.cursor() as cursor:
                cursor.execute("SHOW server_version")
                version = cursor.fetchone()[0]
        except OperationalError as exc:
            raise CommandError(f"Could not connect to {host}.\n{self.hint(str(exc), host)}\n\nDetails: {exc}")
        self.stdout.write(self.style.SUCCESS(f"Connected to {host} (PostgreSQL {version})."))
        self.check_storage()

    def check_storage(self):
        if not documents_in_supabase():
            self.stdout.write("SUPABASE_URL and SUPABASE_SECRET_KEY are blank: documents stay in the media folder.")
            return
        try:
            created = default_storage.ensure_bucket()
        except StorageUnavailable as exc:
            raise CommandError(f"The database works, but document storage does not.\n{exc}\n"
                               "Check SUPABASE_URL and SUPABASE_SECRET_KEY in .env.")
        self.stdout.write(self.style.SUCCESS(
            "API key accepted. Private document bucket " + ("created." if created else "found.")))

    @staticmethod
    def hint(error, host):
        error = error.lower()
        if "password authentication failed" in error:
            return ("The database password is wrong. It is not your Supabase login password. "
                    "Reset it in Supabase (Database Settings) and paste the new one after SUPABASE_DB_PASSWORD=.")
        if "tenant" in error and "not found" in error:
            return "Supabase does not know this project or user. Copy the Session pooler string again, unchanged."
        if host.startswith("db.") and host.endswith(".supabase.co"):
            return ("This is the Direct connection string, which often fails on office networks (it needs IPv6). "
                    "Use the Session pooler string instead.")
        return ("Check the internet connection, that the Supabase project is not paused, and that your firewall "
                "allows outgoing connections on port 5432.")
