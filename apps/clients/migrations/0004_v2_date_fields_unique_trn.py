"""Version 2, step 3 of 3: swap in the date columns and enforce one client per TRN."""
from django.db import migrations, models
from django.db.models import Q

DATE_FIELDS = ["vat_effective_date", "vat_first_due_date", "ct_period_start", "ct_period_end", "ct_statutory_due_date"]


class Migration(migrations.Migration):
    dependencies = [
        ("clients", "0003_v2_convert_dates"),
    ]

    operations = [
        *[migrations.RemoveField("client", name) for name in DATE_FIELDS],
        *[migrations.RenameField("client", f"{name}_new", name) for name in DATE_FIELDS],
        migrations.AlterField(
            model_name="client", name="vat_effective_date",
            field=models.DateField(blank=True, null=True, help_text="VAT registration effective date."),
        ),
        migrations.AlterField(
            model_name="client", name="vat_first_due_date",
            field=models.DateField(blank=True, null=True, help_text="First VAT return due date."),
        ),
        migrations.AlterField(
            model_name="client", name="ct_period_start",
            field=models.DateField(blank=True, null=True, help_text="First Corporate Tax period start date."),
        ),
        migrations.AlterField(
            model_name="client", name="ct_period_end",
            field=models.DateField(blank=True, null=True, help_text="First Corporate Tax period end date."),
        ),
        migrations.AlterField(
            model_name="client", name="ct_statutory_due_date",
            field=models.DateField(blank=True, null=True,
                                   help_text="Corporate Tax return due date (9 months after period end; filled automatically)."),
        ),
        migrations.AddConstraint(
            model_name="client",
            constraint=models.UniqueConstraint(
                condition=~Q(trn="") & ~Q(trn__istartswith="pending"),
                fields=("trn",),
                name="unique_client_trn_when_issued",
                violation_error_message="Another client already has this TRN.",
            ),
        ),
    ]
