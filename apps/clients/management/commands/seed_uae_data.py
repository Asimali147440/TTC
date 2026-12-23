import secrets
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.billing.models import Invoice, InvoiceItem, PaymentReceipt
from apps.clients.models import Client
from apps.corporatetax.models import CorporateTaxFiling
from apps.vat.models import VAT201Return

User = get_user_model()


class Command(BaseCommand):
    help = "Load demonstration data (3 clients, VAT and CT returns, invoices). For demos and testing only."

    def add_arguments(self, parser):
        parser.add_argument("--owner", help="Username to assign the demo clients to (default: first superuser).")

    def handle(self, *args, **options):
        owner = None
        if options.get("owner"):
            owner = User.objects.get(username=options["owner"])
        else:
            owner = User.objects.filter(is_superuser=True).order_by("pk").first()
        if owner is None:
            password = secrets.token_urlsafe(14)
            owner = User.objects.create_superuser(
                username="admin", email="admin@example.com", password=password,
                first_name="Demo", last_name="Administrator", role=User.Role.ADMIN, is_staff=True,
            )
            self.stdout.write(self.style.WARNING(
                f"Created demo administrator 'admin' with password: {password}\n"
                "Change it after your first login. Two-factor set-up will be requested at login."
            ))

        c1, _ = Client.objects.get_or_create(
            trn="100293847500003",
            defaults=dict(
                legal_name="Al-Bustan Logistics & Marine Services LLC",
                arabic_name="شركة البستان للخدمات اللوجستية ش.ذ.م.م",
                trade_license_no="CN-1049281", licensing_authority=Client.LicensingAuthority.DED_DUBAI,
                jurisdiction=Client.Jurisdiction.MAINLAND, emirate=Client.Emirate.DUBAI,
                corporate_tax_trn="100293847500004", entity_type=Client.EntityType.LLC,
                is_vat_registered=True, is_corporate_tax_registered=True,
                contact_person="Rashid Al-Nuaimi", phone="+971 4 332 8900", email="finance@albustanlogistics.ae",
                physical_address="Warehouse 14, Al Quoz Industrial Area 3, Dubai, UAE", assigned_consultant=owner,
            ),
        )
        c2, _ = Client.objects.get_or_create(
            trn="100849201900003",
            defaults=dict(
                legal_name="Gulf Cloud Technologies FZ-LLC", trade_license_no="DMCC-88231",
                licensing_authority=Client.LicensingAuthority.DMCC, jurisdiction=Client.Jurisdiction.FREE_ZONE,
                emirate=Client.Emirate.DUBAI, corporate_tax_trn="100849201900004", entity_type=Client.EntityType.FZ_LLC,
                qualifying_free_zone_person=True, ct_tax_rate=Client.CTRateBasis.QFZP,
                is_vat_registered=True, is_corporate_tax_registered=True,
                contact_person="Sarah Jenkins", phone="+971 4 456 1234", email="sarah.j@gulfcloud.io",
                physical_address="Unit 2204, Almas Tower, JLT, DMCC, Dubai, UAE", assigned_consultant=owner,
            ),
        )
        c3, _ = Client.objects.get_or_create(
            trn="100384719200003",
            defaults=dict(
                legal_name="Falcon Apex Project Management Consultancy", trade_license_no="CN-2940182",
                licensing_authority=Client.LicensingAuthority.DED_ABU_DHABI, jurisdiction=Client.Jurisdiction.MAINLAND,
                emirate=Client.Emirate.ABU_DHABI, corporate_tax_trn="100384719200004",
                entity_type=Client.EntityType.SOLE_ESTABLISHMENT, is_vat_registered=True,
                contact_person="Hassan Al-Zaabi", phone="+971 2 677 4400", email="hassan@falconapex.ae",
                physical_address="Office 802, Al Ghaith Tower, Hamdan Street, Abu Dhabi, UAE", assigned_consultant=owner,
            ),
        )

        VAT201Return.objects.get_or_create(
            client=c1, tax_period="Q3 2026 (01 Jul - 30 Sep 2026)",
            defaults=dict(
                period_start=date(2026, 7, 1), period_end=date(2026, 9, 30),
                box1_dubai_aed=Decimal("1650000.00"), box1_abu_dhabi_aed=Decimal("200000.00"), zero_rated_supplies_aed=Decimal("420000.00"),
                standard_rated_expenses_aed=Decimal("824000.00"), recoverable_input_vat_aed=Decimal("41200.00"),
                status=VAT201Return.Status.FILED_EMARATAX, emara_tax_arn="2026-VAT-9823410",
                prepared_by=owner, approved_by=owner,
            ),
        )
        VAT201Return.objects.get_or_create(
            client=c2, tax_period="Q3 2026 (01 Jul - 30 Sep 2026)",
            defaults=dict(
                period_start=date(2026, 7, 1), period_end=date(2026, 9, 30),
                box1_dubai_aed=Decimal("780000.00"), zero_rated_supplies_aed=Decimal("1200000.00"),
                standard_rated_expenses_aed=Decimal("570000.00"), recoverable_input_vat_aed=Decimal("28500.00"),
                status=VAT201Return.Status.DRAFT_PREPARED, prepared_by=owner,
            ),
        )

        CorporateTaxFiling.objects.get_or_create(
            client=c1, financial_year_label="FY 2025 (01 Jan 2025 - 31 Dec 2025)",
            defaults=dict(
                period_start=date(2025, 1, 1), period_end=date(2025, 12, 31),
                total_revenue_aed=Decimal("9400000.00"), accounting_net_profit_aed=Decimal("1850000.00"),
                non_deductible_expenses_aed=Decimal("70000.00"),
                status=CorporateTaxFiling.Status.FILED_FTA, fta_ack_number="FTA-CT-2026-881920", prepared_by=owner,
            ),
        )
        CorporateTaxFiling.objects.get_or_create(
            client=c2, financial_year_label="FY 2025 (01 Jan 2025 - 31 Dec 2025)",
            defaults=dict(
                period_start=date(2025, 1, 1), period_end=date(2025, 12, 31),
                total_revenue_aed=Decimal("4100000.00"), accounting_net_profit_aed=Decimal("950000.00"),
                qualifying_free_zone_person=True, qfzp_non_qualifying_revenue_aed=Decimal("120000.00"),
                qfzp_non_qualifying_income_aed=Decimal("40000.00"),
                status=CorporateTaxFiling.Status.DRAFT_COMPUTATION, prepared_by=owner,
            ),
        )

        if not Invoice.objects.filter(client=c1).exists():
            inv1 = Invoice.objects.create(client=c1, date=date(2026, 10, 15), due_date=date(2026, 10, 31), created_by=owner)
            InvoiceItem.objects.create(invoice=inv1, description="Quarterly VAT 201 return and EmaraTax filing (Q3 2026)",
                                       unit_price_aed=Decimal("5000.00"))
            InvoiceItem.objects.create(invoice=inv1, description="Corporate Tax annual return (FY 2025)",
                                       unit_price_aed=Decimal("7000.00"))
            inv1.recalculate()
            PaymentReceipt.objects.create(invoice=inv1, amount_aed=inv1.total_amount_aed, payment_date=date(2026, 10, 20),
                                          reference_number="ENBD-TXN-984210", recorded_by=owner)
        if not Invoice.objects.filter(client=c2).exists():
            inv2 = Invoice.objects.create(client=c2, date=date(2026, 10, 20), due_date=date(2026, 11, 5), created_by=owner)
            InvoiceItem.objects.create(invoice=inv2, description="Qualifying Free Zone Person study and documentation",
                                       unit_price_aed=Decimal("6000.00"))
            InvoiceItem.objects.create(invoice=inv2, description="Monthly retainer – VAT advisory and record keeping",
                                       unit_price_aed=Decimal("2500.00"))
            inv2.recalculate()

        self.stdout.write(self.style.SUCCESS("Demo data loaded: 3 clients, 2 VAT returns, 2 CT filings, 2 invoices."))
