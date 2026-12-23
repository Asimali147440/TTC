from django.core.management.base import BaseCommand, CommandError

from apps.core.transfer import TransferError, import_bundle, read_manifest, site_is_empty


class Command(BaseCommand):
    help = "Load an export made with export_for_server into this NEW, empty installation."

    def add_arguments(self, parser):
        parser.add_argument("bundle", help="The trackwise-export-*.zip file")
        parser.add_argument("--yes", action="store_true", help="Do not ask for confirmation.")

    def handle(self, *args, **options):
        try:
            manifest = read_manifest(options["bundle"])
        except TransferError as exc:
            raise CommandError(str(exc))
        counts = manifest["counts"]
        self.stdout.write(f"Export from {manifest['created_at'][:16]}: {counts['clients']} clients, "
                          f"{counts['invoices']} invoices, {len(manifest['files'])} document files, {counts['users']} staff.")
        if not site_is_empty():
            raise CommandError("This server already holds client records. Import works only on a new installation.")
        if not options["yes"]:
            answer = input("Everything currently on this server (including any staff accounts) will be replaced. "
                           "Type IMPORT to continue: ")
            if answer.strip() != "IMPORT":
                raise CommandError("Cancelled.")
        try:
            import_bundle(options["bundle"])
        except TransferError as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(
            "Import finished and the audit log verifies. Staff sign in with the same usernames and passwords"
            + ("." if manifest.get("two_factor_included") else "; Admins and Partners set up two-factor again.")))
