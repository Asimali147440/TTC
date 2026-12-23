"""Hash-chain the audit entries written by version 1, so the whole history can be verified."""
from django.db import migrations


def backfill(apps, schema_editor):
    from apps.accounts.models import audit_entry_hash

    AuditLog = apps.get_model("accounts", "AuditLog")
    AuditChainHead = apps.get_model("accounts", "AuditChainHead")
    prev = ""
    for entry in AuditLog.objects.select_related("user").order_by("id").iterator():
        username = entry.username or (entry.user.username if entry.user_id else "")
        entry_hash = audit_entry_hash(prev, entry.created_at, entry.user_id, username, entry.action,
                                      entry.resource_type, entry.resource_id, entry.description, entry.ip_address)
        AuditLog.objects.filter(pk=entry.pk).update(username=username, prev_hash=prev, entry_hash=entry_hash)
        prev = entry_hash
    AuditChainHead.objects.update_or_create(pk=1, defaults={"last_hash": prev})


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_v2_security")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
