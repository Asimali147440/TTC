from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import AuditLog
from apps.core.audit import log_event
from apps.core.transfer import TransferError, export_bundle


class Command(BaseCommand):
    help = ("Pack this whole installation (all records and client documents) into one .zip to move it to a web "
            "server. The file is CONFIDENTIAL: it holds every client record and the staff password hashes.")

    def add_arguments(self, parser):
        parser.add_argument("--output", help="File to write (default: trackwise-export-<date>.zip here).")
        parser.add_argument("--include-2fa", action="store_true",
                            help="Also move authenticator-app devices (otherwise staff set them up again).")

    def handle(self, *args, **options):
        output = options["output"] or f"trackwise-export-{timezone.localtime():%Y%m%d-%H%M}.zip"
        try:
            call_command("verify_audit_log", stdout=self.stdout)
        except CommandError as exc:
            raise CommandError(f"Fix the audit log before exporting: {exc}")
        try:
            log_event(None, AuditLog.Action.SYSTEM_EXPORTED, "System", "",
                      f"Whole installation exported to {output} for moving to a server.")
            manifest = export_bundle(output, include_two_factor=options["include_2fa"])
        except TransferError as exc:
            raise CommandError(str(exc))
        counts = manifest["counts"]
        self.stdout.write(self.style.SUCCESS(
            f"Export written: {output}\n  {counts['clients']} clients, {counts['invoices']} invoices, "
            f"{counts['documents']} documents ({len(manifest['files'])} files), {counts['users']} staff accounts.\n"
            "Treat this file as confidential. Delete it once the server import has been checked."))
