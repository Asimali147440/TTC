"""Version 2 kept Box 1 as one total. Put that total on the client's own emirate line (1a–1g)."""
from django.db import migrations

FIELD = {
    "Abu Dhabi": "box1_abu_dhabi_aed", "Dubai": "box1_dubai_aed", "Sharjah": "box1_sharjah_aed",
    "Ajman": "box1_ajman_aed", "Umm Al Quwain": "box1_umm_al_quwain_aed",
    "Ras Al Khaimah": "box1_ras_al_khaimah_aed", "Fujairah": "box1_fujairah_aed",
}


def forwards(apps, schema_editor):
    VAT201Return = apps.get_model("vat", "VAT201Return")
    for emirate, field in FIELD.items():
        for pk, total in (VAT201Return.objects.filter(client__emirate=emirate, standard_rated_supplies_aed__gt=0)
                          .values_list("pk", "standard_rated_supplies_aed")):
            VAT201Return.objects.filter(pk=pk).update(**{field: total})
    # Any emirate value we do not recognise: Dubai, with a note so someone checks it.
    for pk, total, notes in (VAT201Return.objects.exclude(client__emirate__in=list(FIELD))
                             .filter(standard_rated_supplies_aed__gt=0).values_list("pk", "standard_rated_supplies_aed", "notes")):
        VAT201Return.objects.filter(pk=pk).update(
            box1_dubai_aed=total, notes=(notes + "\n" if notes else "") + "[v3 upgrade] Box 1 put on Dubai; check the emirate split.")


def backwards(apps, schema_editor):
    pass  # standard_rated_supplies_aed still holds the total


class Migration(migrations.Migration):
    dependencies = [("vat", "0003_v3_vat201_boxes_imports_history"), ("clients", "0007_v3_einvoicing_calendar_history")]
    operations = [migrations.RunPython(forwards, backwards)]
