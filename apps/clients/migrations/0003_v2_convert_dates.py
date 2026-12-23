"""Version 2, step 2 of 3: copy the old text dates into the new date columns."""
from django.db import migrations

from apps.clients.migrations._v2_helpers import convert_dates


class Migration(migrations.Migration):
    dependencies = [
        ("clients", "0002_v2_add_date_columns"),
    ]

    operations = [
        migrations.RunPython(convert_dates, migrations.RunPython.noop),
    ]
