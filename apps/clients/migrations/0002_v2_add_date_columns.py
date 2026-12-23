"""Version 2, step 1 of 3: refuse to upgrade if two clients share a TRN; add date columns."""
from django.db import migrations, models

from apps.clients.migrations._v2_helpers import DATE_FIELDS, check_duplicate_trns


class Migration(migrations.Migration):
    dependencies = [
        ("clients", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(check_duplicate_trns, migrations.RunPython.noop),
        *[
            migrations.AddField("client", f"{name}_new", models.DateField(null=True, blank=True))
            for name in DATE_FIELDS
        ],
    ]
