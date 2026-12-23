from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.supabase_storage import StorageUnavailable, documents_in_supabase, upload_local_documents


class Command(BaseCommand):
    help = "Copy documents from the local media folder to Supabase Storage. Safe to repeat; local files are kept."

    def handle(self, *args, **options):
        if not documents_in_supabase():
            self.stdout.write("SUPABASE_URL is blank: documents stay in the local media folder.")
            return
        try:
            copied, missing = upload_local_documents(settings.MEDIA_ROOT)
        except StorageUnavailable as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(f"{copied} document(s) copied to Supabase Storage."))
        if missing:
            self.stdout.write(self.style.WARNING(
                f"{len(missing)} document(s) are in neither place, for example {missing[0]}."))
