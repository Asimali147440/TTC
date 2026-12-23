from datetime import date
from decimal import Decimal

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import User
from apps.billing.models import Invoice
from apps.clients.models import Client
from apps.corporatetax.models import CorporateTaxFiling
from apps.vat.models import VAT201Return

PASSWORD = "Correct-Horse-Battery-9"


def totp_code(device):
    return str(TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift).token()).zfill(6)


def make_user(username, role, **extra):
    return User.objects.create_user(username, f"{username}@example.com", PASSWORD, role=role,
                                    first_name=username.title(), **extra)


class BaseTestCase(TestCase):
    """Seeded data, four roles, and a helper that logs in like a real user (2FA included)."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser("admin", "admin@example.com", PASSWORD, first_name="Ada")
        call_command("seed_uae_data", owner="admin", verbosity=0)
        cls.partner = make_user("partner", User.Role.TAX_PARTNER)
        cls.consultant = make_user("consultant", User.Role.CONSULTANT)
        cls.auditor = make_user("auditor", User.Role.AUDITOR)
        cls.c1 = Client.objects.get(trn="100293847500003")
        cls.c2 = Client.objects.get(trn="100849201900003")
        cls.c3 = Client.objects.get(trn="100384719200003")
        # The consultant (lead) and auditor (team) look after Falcon Apex only.
        cls.c3.assigned_consultant = cls.consultant
        cls.c3.save()
        cls.c3.team.add(cls.auditor)
        cls.vat_filed = VAT201Return.objects.get(client=cls.c1)
        cls.vat_draft = VAT201Return.objects.get(client=cls.c2)
        cls.ct_filed = CorporateTaxFiling.objects.get(client=cls.c1)
        cls.ct_qfzp = CorporateTaxFiling.objects.get(client=cls.c2)
        cls.inv_paid = Invoice.objects.get(client=cls.c1)
        cls.inv_open = Invoice.objects.get(client=cls.c2)

    def setUp(self):
        cache.clear()

    def login(self, user, client=None):
        """Log in and pass two-factor, as the middleware requires for admins and partners."""
        client = client or self.client
        client.force_login(user)
        device = TOTPDevice.objects.filter(user=user, confirmed=True).first()
        if device is None:
            device = TOTPDevice.objects.create(user=user, name="test", confirmed=True)
        session = client.session
        session[DEVICE_ID_SESSION_KEY] = device.persistent_id
        session.save()
        return client

    def vat_data(self, **over):
        data = dict(client=self.c3.pk, tax_period="Q4 2026", period_start="2026-10-01", period_end="2026-12-31",
                    due_date="", return_frequency="Quarterly", box1_dubai_aed="100000",
                    box1_abu_dhabi_aed="0", box1_sharjah_aed="0", box1_ajman_aed="0", box1_umm_al_quwain_aed="0",
                    box1_ras_al_khaimah_aed="0", box1_fujairah_aed="0", tourist_refunds_aed="0", imports_aed="0",
                    import_adjustments_aed="0",
                    reverse_charge_supplies_aed="0", zero_rated_supplies_aed="0", exempt_supplies_aed="0",
                    standard_rated_expenses_aed="0", recoverable_input_vat_aed="0",
                    reverse_charge_recoverable_percent="100", status="Pending", emara_tax_arn="", notes="")
        data.update(over)
        return data

    def ct_data(self, **over):
        data = dict(client=self.c3.pk, financial_year_label="FY 2026", period_start="2026-01-01",
                    period_end="2026-12-31", statutory_due_date="", total_revenue_aed="2000000",
                    accounting_net_profit_aed="1000000", exempt_income_aed="0", non_deductible_expenses_aed="0",
                    tax_losses_brought_forward_aed="0", qfzp_non_qualifying_revenue_aed="0",
                    qfzp_non_qualifying_income_aed="0", status="Pending Books", fta_ack_number="", notes="")
        data.update(over)
        return data

    def invoice_data(self, lines, **over):
        data = {"client": self.c3.pk, "date": "2026-12-01", "supply_date": "", "due_date": "2026-12-15", "notes": "",
                "items-TOTAL_FORMS": str(len(lines)), "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "50"}
        for i, (desc, qty, price, cat) in enumerate(lines):
            data.update({f"items-{i}-description": desc, f"items-{i}-quantity": qty,
                         f"items-{i}-unit_price_aed": price, f"items-{i}-vat_category": cat})
        data.update(over)
        return data
