from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = ("Everything that should run once a day: create returns for new tax periods, issue recurring invoices, "
            "mark overdue invoices, email deadline reminders and check the audit log. Schedule this one command.")

    def add_arguments(self, parser):
        parser.add_argument("--no-email", action="store_true", help="Skip the reminder emails.")

    def handle(self, *args, **options):
        steps = [("create_upcoming_returns", {}), ("issue_recurring_invoices", {}), ("refresh_invoice_status", {})]
        if not options["no_email"]:
            steps.append(("send_deadline_reminders", {}))
        steps.append(("verify_audit_log", {}))
        failed = []
        for name, kwargs in steps:
            self.stdout.write(f"→ {name}")
            try:
                call_command(name, stdout=self.stdout, stderr=self.stderr, **kwargs)
            except Exception as exc:  # keep going; report at the end
                failed.append(name)
                self.stderr.write(self.style.ERROR(f"{name} failed: {exc}"))
        if failed:
            raise SystemExit(f"Daily jobs finished with errors in: {', '.join(failed)}")
        self.stdout.write(self.style.SUCCESS("Daily jobs finished."))
