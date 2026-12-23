from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import AuditChainHead, AuditLog


class Command(BaseCommand):
    help = "Re-check the audit log hash chain. Any edited or deleted entry breaks the chain."

    def handle(self, *args, **options):
        prev = ""
        checked = 0
        for entry in AuditLog.objects.order_by("id").iterator():
            if entry.prev_hash != prev:
                raise CommandError(f"Chain broken before entry #{entry.pk}: an earlier entry was removed or altered.")
            if entry.compute_hash() != entry.entry_hash:
                raise CommandError(f"Entry #{entry.pk} has been altered since it was written.")
            prev = entry.entry_hash
            checked += 1
        head = AuditChainHead.objects.filter(pk=1).first()
        if head and head.last_hash != prev:
            raise CommandError("The newest entries have been removed (chain head does not match).")
        self.stdout.write(self.style.SUCCESS(f"Audit log intact: {checked} entries verified."))
