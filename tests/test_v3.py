"""Version 3: staff web access, compliance calendar, VAT 201 boxes and import, credit notes,
recurring invoices, receivables, statements and change history."""
import io
import re
from datetime import date, timedelta
from decimal import Decimal as D
from io import StringIO

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import AuditLog, User, UserProfile
from apps.billing.models import CreditNote, Invoice, InvoiceItem, PaymentReceipt, RecurringInvoice, RecurringInvoiceLine
from apps.billing.views import ageing_rows, statement_lines
from apps.clients.models import Client
from apps.compliance import deadlines, einvoicing, generator, ical, penalties
from apps.corporatetax.models import CorporateTaxFiling
from apps.vat.models import VAT201Return, VATImportBatch

from .helpers import PASSWORD, BaseTestCase

TODAY = timezone.localdate()
GOOD_PASSWORD = "A-much-longer-passphrase-77"


def invite_link(text):
    match = re.search(r"https?://[^\s\"<]+/accounts/reset/[^\s\"<]+/", text)
    assert match, "no set-password link found"
    return match.group(0).split("://", 1)[1].split("/", 1)[1]  # path only


# ---------------------------------------------------------------------------
# Staff access on the web
# ---------------------------------------------------------------------------
class InvitationTests(BaseTestCase):
    def invite(self, **over):
        data = {"username": "newbie", "email": "newbie@example.com", "first_name": "New", "last_name": "Bie",
                "role": "CONSULTANT", "is_active": "on"}
        data.update(over)
        return self.client.post(reverse("accounts:user_create"), data)

    @override_settings(EMAIL_CONFIGURED=True)
    def test_invite_by_email_then_set_password(self):
        self.login(self.admin)
        r = self.invite()
        self.assertEqual(r.status_code, 302)
        user = User.objects.get(username="newbie")
        self.assertFalse(user.has_usable_password())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("newbie@example.com", mail.outbox[0].to)
        path = "/" + invite_link(mail.outbox[0].body)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.INVITATION_SENT).exists())

        anon = self.client_class()
        r = anon.get(path, follow=True)
        self.assertContains(r, "new_password1")
        set_url = r.redirect_chain[-1][0]
        r = anon.post(set_url, {"new_password1": "Short1!", "new_password2": "Short1!"})
        self.assertContains(r, "at least 12 characters")
        r = anon.post(set_url, {"new_password1": GOOD_PASSWORD, "new_password2": GOOD_PASSWORD})
        self.assertEqual(r.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(user.check_password(GOOD_PASSWORD))
        # The link is single-use.
        self.assertNotContains(anon.get(path, follow=True), "new_password1")

    def test_without_email_the_admin_sees_the_link_once(self):
        self.login(self.admin)
        r = self.invite()
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "/accounts/reset/")
        self.assertContains(r, "data-copy")
        self.assertEqual(len(mail.outbox), 0)

    def test_only_admin_can_invite(self):
        self.login(self.partner)
        self.assertEqual(self.invite().status_code, 403)

    def test_duplicate_email_is_refused(self):
        self.login(self.admin)
        r = self.invite(email="consultant@example.com")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(User.objects.filter(username="newbie").exists())


class PasswordResetTests(BaseTestCase):
    @override_settings(EMAIL_CONFIGURED=True)
    def test_reset_email_for_known_address_only_and_same_answer(self):
        r1 = self.client.post(reverse("accounts:password_reset"), {"email": "consultant@example.com"})
        r2 = self.client.post(reverse("accounts:password_reset"), {"email": "nobody@example.com"})
        self.assertRedirects(r1, reverse("accounts:password_reset_done"))
        self.assertRedirects(r2, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.PASSWORD_RESET_REQUESTED).count(), 2)

    @override_settings(EMAIL_CONFIGURED=True, PASSWORD_RESET_REQUESTS_PER_HOUR=3)
    def test_requests_are_throttled_per_ip(self):
        for _ in range(6):
            self.client.post(reverse("accounts:password_reset"), {"email": "consultant@example.com"})
        self.assertEqual(len(mail.outbox), 3)

    def test_login_page_links_to_reset(self):
        self.assertContains(self.client.get(reverse("accounts:login")), reverse("accounts:password_reset"))


class InstallableAppTests(BaseTestCase):
    def test_manifest_and_icons(self):
        r = self.client.get("/manifest.webmanifest")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "application/manifest+json")
        data = r.json()
        self.assertEqual(data["display"], "standalone")
        self.assertEqual({i["sizes"] for i in data["icons"]}, {"192x192", "512x512"})
        self.login(self.consultant)
        page = self.client.get(reverse("reports:dashboard")).content.decode()
        self.assertIn('rel="manifest"', page)
        self.assertIn('rel="apple-touch-icon"', page)


class SearchTests(BaseTestCase):
    def test_search_finds_only_visible_records(self):
        self.login(self.consultant)
        r = self.client.get(reverse("compliance:search"), {"q": "Falcon"})
        self.assertContains(r, self.c3.legal_name)
        r = self.client.get(reverse("compliance:search"), {"q": self.c1.trn})
        self.assertNotContains(r, self.c1.legal_name)
        self.login(self.partner)
        r = self.client.get(reverse("compliance:search"), {"q": self.inv_open.invoice_number})
        self.assertContains(r, self.inv_open.get_absolute_url())


# ---------------------------------------------------------------------------
# Compliance calendar, penalties, e-invoicing
# ---------------------------------------------------------------------------
class PenaltyTests(BaseTestCase):
    def test_late_payment_is_14_percent_a_year_per_month_or_part(self):
        amount, months = penalties.late_payment_penalty(D("12000"), date(2026, 1, 28), date(2026, 3, 1))
        self.assertEqual((amount, months), (D("280.00"), 2))
        self.assertEqual(penalties.late_payment_penalty(D("12000"), date(2026, 1, 28), date(2026, 1, 28)), (D("0.00"), 0))
        self.assertEqual(penalties.late_payment_penalty(D("12000"), date(2026, 1, 28), date(2026, 1, 29))[1], 1)

    def test_ct_late_return_500_then_1000(self):
        self.assertEqual(penalties.ct_late_filing_penalty(date(2025, 9, 30), date(2025, 10, 1)), (D("500.00"), 1))
        amount, months = penalties.ct_late_filing_penalty(date(2025, 9, 30), date(2026, 10, 15))
        self.assertEqual((amount, months), (D("7000.00"), 13))

    def test_vat_estimate_mentions_old_regime_before_april_2026(self):
        v = VAT201Return.objects.create(client=self.c3, tax_period="Old", period_start=date(2025, 10, 1),
                                        period_end=date(2025, 12, 31), box1_abu_dhabi_aed=D("100000"))
        amount, note = penalties.estimate_for_vat(v, date(2026, 2, 1))
        self.assertGreater(amount, 0)
        self.assertIn("earlier penalty rules", note)


class CalendarTests(BaseTestCase):
    def test_generator_creates_started_periods_once(self):
        Client.objects.filter(pk=self.c3.pk).update(vat_next_period_start=date(2026, 7, 1), vat_filing_frequency="Quarterly")
        made = generator.create_vat_returns(Client.objects.filter(pk=self.c3.pk), date(2026, 12, 20))
        self.assertEqual([(v.period_start, v.period_end) for v in made],
                         [(date(2026, 7, 1), date(2026, 9, 30)), (date(2026, 10, 1), date(2026, 12, 31))])
        self.assertEqual(made[0].due_date, date(2026, 10, 28))
        self.c3.refresh_from_db()
        self.assertEqual(self.c3.vat_next_period_start, date(2027, 1, 1))
        self.assertEqual(generator.create_vat_returns(Client.objects.filter(pk=self.c3.pk), date(2026, 12, 20)), [])

    def test_generate_button_is_scoped_and_audited(self):
        Client.objects.filter(pk__in=[self.c1.pk, self.c3.pk]).update(
            vat_next_period_start=TODAY.replace(day=1), vat_filing_frequency="Monthly")
        self.login(self.auditor)
        self.client.post(reverse("compliance:generate_returns"))
        self.assertTrue(VAT201Return.objects.filter(client=self.c3, period_start=TODAY.replace(day=1)).exists())
        self.assertFalse(VAT201Return.objects.filter(client=self.c1, period_start=TODAY.replace(day=1)).exists())
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.RETURNS_GENERATED).exists())

    def test_calendar_page_shows_overdue_with_penalty(self):
        VAT201Return.objects.create(client=self.c3, tax_period="Late one", period_start=TODAY - timedelta(days=150),
                                    period_end=TODAY - timedelta(days=100), box1_abu_dhabi_aed=D("200000"))
        self.login(self.consultant)
        r = self.client.get(reverse("compliance:calendar"))
        self.assertContains(r, "Late one")
        self.assertContains(r, "Overdue")
        self.assertContains(r, "Estimated penalties so far")
        self.assertNotContains(r, self.c2.legal_name)

    def test_feed_is_private_per_user_and_can_be_reset(self):
        VAT201Return.objects.create(client=self.c3, tax_period="Q, Feed; test", period_start=TODAY - timedelta(days=20),
                                    period_end=TODAY + timedelta(days=10))
        self.login(self.consultant)
        self.client.post(reverse("compliance:calendar_token"))
        token = UserProfile.objects.get(user=self.consultant).calendar_token
        self.assertGreaterEqual(len(token), 40)
        feed = self.client_class().get(reverse("compliance:calendar_feed", args=[token]))
        self.assertEqual(feed.status_code, 200)
        self.assertEqual(feed["Content-Type"], "text/calendar; charset=utf-8")
        body = feed.content.decode()
        self.assertIn("BEGIN:VEVENT", body)
        self.assertIn("Q\\, Feed\\; test", body.replace("\r\n ", ""))
        self.assertIn("URL:http://testserver/vat/", body.replace("\r\n ", ""))
        self.assertNotIn(self.c1.legal_name, body)
        self.assertTrue(all(len(line.encode()) <= 75 for line in body.split("\r\n")))
        # New link: the old one stops working. Switch off: no link at all.
        self.client.post(reverse("compliance:calendar_token"))
        self.assertEqual(self.client_class().get(reverse("compliance:calendar_feed", args=[token])).status_code, 404)
        self.client.post(reverse("compliance:calendar_token"), {"action": "remove"})
        self.assertIsNone(UserProfile.objects.get(user=self.consultant).calendar_token)
        self.assertEqual(self.client_class().get(reverse("compliance:calendar_feed", args=["x" * 43])).status_code, 404)

    def test_feed_stops_for_deactivated_staff(self):
        UserProfile.objects.filter(user=self.consultant).update(calendar_token="t" * 43)
        User.objects.filter(pk=self.consultant.pk).update(is_active=False)
        self.assertEqual(self.client.get(reverse("compliance:calendar_feed", args=["t" * 43])).status_code, 404)

    def test_ical_folding_handles_long_arabic_text(self):
        Client.objects.filter(pk=self.c3.pk).update(legal_name="شركة " * 30)
        self.c3.refresh_from_db()
        items = deadlines.collect(self.admin, TODAY, TODAY + timedelta(days=400), client_ids=[self.c3.pk])
        VAT201Return.objects.create(client=self.c3, tax_period="Long", period_start=TODAY, period_end=TODAY + timedelta(days=5))
        items = deadlines.collect(self.admin, TODAY, TODAY + timedelta(days=400), client_ids=[self.c3.pk])
        body = ical.build(items, "Test", "https://example.com")
        for line in body.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)
        unfolded = body.replace("\r\n ", "")
        self.assertIn("شركة " * 3, unfolded)

    @override_settings(EMAIL_CONFIGURED=True)
    def test_reminder_emails_respect_opt_out(self):
        VAT201Return.objects.create(client=self.c3, tax_period="Due soon", period_start=TODAY - timedelta(days=30),
                                    period_end=TODAY - timedelta(days=25))
        call_command("send_deadline_reminders", stdout=StringIO())
        recipients = sorted(e for m in mail.outbox for e in m.to)
        self.assertIn("consultant@example.com", recipients)
        self.assertIn("auditor@example.com", recipients)
        mail.outbox.clear()
        UserProfile.objects.filter(user=self.consultant).update(email_reminders=False)
        call_command("send_deadline_reminders", stdout=StringIO())
        self.assertNotIn("consultant@example.com", [e for m in mail.outbox for e in m.to])

    def test_daily_jobs_run_cleanly(self):
        out = StringIO()
        call_command("daily_jobs", "--no-email", stdout=out)
        self.assertIn("Daily jobs finished", out.getvalue())


class EInvoicingTests(BaseTestCase):
    def test_readiness_states(self):
        c = self.c3
        c.einvoicing_band = ""
        self.assertEqual(einvoicing.readiness(c, date(2026, 12, 20)).status, "not assessed")
        c.einvoicing_band = "large"
        self.assertEqual(einvoicing.readiness(c, date(2026, 9, 1)).status, "on track")
        self.assertEqual(einvoicing.readiness(c, date(2026, 12, 20)).status, "ASP overdue")
        c.einvoicing_asp_appointed_on = date(2026, 10, 1)
        self.assertEqual(einvoicing.readiness(c, date(2026, 12, 20)).status, "on track")
        self.assertEqual(einvoicing.readiness(c, date(2027, 1, 2)).status, "go-live overdue")
        c.einvoicing_live_on = date(2027, 1, 1)
        self.assertEqual(einvoicing.readiness(c, date(2027, 1, 2)).status, "live")

    def test_page_and_client_form_rule(self):
        self.login(self.partner)
        self.assertEqual(self.client.get(reverse("compliance:einvoicing")).status_code, 200)
        from apps.clients.forms import ClientForm

        form = ClientForm(instance=self.c3, user=self.partner)
        data = {k: v for k, v in form.initial.items() if v is not None and not isinstance(v, list)}
        data.update(einvoicing_band="other", einvoicing_live_on="2027-07-01", einvoicing_asp_appointed_on="")
        bound = ClientForm(data, instance=self.c3, user=self.partner)
        bound.is_valid()
        self.assertIn("einvoicing_asp_appointed_on", bound.errors)


# ---------------------------------------------------------------------------
# VAT 201
# ---------------------------------------------------------------------------
class VAT201BoxTests(BaseTestCase):
    def test_full_box_arithmetic(self):
        v = VAT201Return.objects.create(
            client=self.c3, tax_period="Boxes", period_start=date(2026, 1, 1), period_end=date(2026, 3, 31),
            box1_dubai_aed=D("100000"), box1_abu_dhabi_aed=D("50000.10"), tourist_refunds_aed=D("10000"),
            imports_aed=D("20000"), import_adjustments_aed=D("-2000"), reverse_charge_supplies_aed=D("4000"),
            standard_rated_expenses_aed=D("30000"), recoverable_input_vat_aed=D("1500"))
        self.assertEqual(v.standard_rated_supplies_aed, D("150000.10"))
        self.assertEqual(v.standard_rated_vat_aed, D("7500.01"))
        self.assertEqual(v.tourist_refunds_vat_aed, D("-500.00"))
        self.assertEqual(v.imports_vat_aed, D("1000.00"))
        self.assertEqual(v.import_adjustments_vat_aed, D("-100.00"))
        self.assertEqual(v.total_output_vat_aed, D("8100.01"))       # 7500.01 − 500 + 200 + 1000 − 100
        self.assertEqual(v.reverse_charge_input_vat_aed, D("1100.00"))  # (200 + 1000 − 100) × 100%
        self.assertEqual(v.total_input_vat_aed, D("2600.00"))
        self.assertEqual(v.net_vat_due_aed, D("5500.01"))
        v.reverse_charge_recoverable_percent = D("50")
        v.save()
        self.assertEqual(v.reverse_charge_input_vat_aed, D("550.00"))

    def test_form_and_detail_show_every_box(self):
        self.login(self.consultant)
        r = self.client.post(reverse("vat:create"), self.vat_data(box1_dubai_aed="1000", box1_sharjah_aed="3000",
                                                                  tourist_refunds_aed="100"))
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        v = VAT201Return.objects.get(client=self.c3, tax_period="Q4 2026")
        self.assertEqual(v.standard_rated_vat_aed, D("200.00"))
        page = self.client.get(v.get_absolute_url())
        for text in ("1a", "1g", "Fujairah", "Tax refunds provided to tourists", "Goods imported into the UAE"):
            self.assertContains(page, text)


CSV_OK = """Type,Category,Emirate,Net Amount,VAT Amount,Date,Invoice Number
sale,standard,Dubai,"10,000.00",,2026-10-05,INV-1
sale,standard,AUH,2500,,05/11/2026,INV-2
sale,zero,,8000,,2026-10-20,INV-3
sale,exempt,,1200,,,INV-4
purchase,standard,,4000,190,2026-11-08,B-1
purchase,standard,,1000,,2026-11-09,B-2
purchase,reverse_charge,,3000,,2026-11-15,B-3
purchase,import,,6000,,2026-12-01,C-1
sale,out_of_scope,,999,,2026-12-02,X-1
"""


class VATImportTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.ret = VAT201Return.objects.create(client=self.c3, tax_period="Q4 2026", period_start=date(2026, 10, 1),
                                               period_end=date(2026, 12, 31), box1_fujairah_aed=D("777"))
        self.login(self.auditor)

    def upload(self, content, name="register.csv"):
        data = content if isinstance(content, bytes) else content.encode()
        return self.client.post(reverse("vat:import", args=[self.ret.pk]),
                                {"action": "check", "register": SimpleUploadedFile(name, data)})

    def test_check_then_apply(self):
        self.upload(CSV_OK)
        page = self.client.get(self.ret.get_absolute_url())
        self.assertContains(page, "9 rows read")
        self.assertContains(page, "Apply to this return")
        self.ret.refresh_from_db()
        self.assertEqual(self.ret.box1_dubai_aed, D("0"))  # nothing changes before Apply
        self.client.post(reverse("vat:import", args=[self.ret.pk]), {"action": "apply"})
        self.ret.refresh_from_db()
        self.assertEqual(self.ret.box1_dubai_aed, D("10000.00"))
        self.assertEqual(self.ret.box1_abu_dhabi_aed, D("2500.00"))
        self.assertEqual(self.ret.box1_fujairah_aed, D("0.00"))  # replaced
        self.assertEqual(self.ret.zero_rated_supplies_aed, D("8000.00"))
        self.assertEqual(self.ret.exempt_supplies_aed, D("1200.00"))
        self.assertEqual(self.ret.standard_rated_expenses_aed, D("5000.00"))
        self.assertEqual(self.ret.recoverable_input_vat_aed, D("240.00"))  # 190 given + 5% of 1000
        self.assertEqual(self.ret.reverse_charge_supplies_aed, D("3000.00"))
        self.assertEqual(self.ret.imports_aed, D("6000.00"))
        batch = VATImportBatch.objects.get(vat_return=self.ret)
        self.assertEqual(batch.rows, 9)
        self.assertEqual(len(batch.sha256), 64)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.VAT_DATA_IMPORTED).exists())
        # Same file again is flagged.
        self.upload(CSV_OK)
        self.assertContains(self.client.get(self.ret.get_absolute_url()), "imported into this return before")

    def test_bad_rows_block_the_import(self):
        bad = CSV_OK + "sale,standard,,500,,2026-10-01,NO-EMIRATE\nsale,standard,Dubai,abc,,,BAD-NUM\n" \
                       "sale,zero,,100,,2026-09-30,TOO-EARLY\nrefund,zero,,1,,,BAD-TYPE\n"
        self.upload(bad)
        page = self.client.get(self.ret.get_absolute_url())
        for text in ("NO-EMIRATE", "need an emirate", "BAD-NUM", "TOO-EARLY", "outside the return period", "BAD-TYPE"):
            self.assertContains(page, text)
        self.assertNotContains(page, "Apply to this return")
        self.client.post(reverse("vat:import", args=[self.ret.pk]), {"action": "apply"})
        self.ret.refresh_from_db()
        self.assertEqual(self.ret.box1_fujairah_aed, D("777.00"))

    def test_excel_file(self):
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.append(["type", "category", "emirate", "net_amount", "date"])
        ws.append(["sale", "standard", "Sharjah", 4000, date(2026, 11, 1)])
        ws.append(["purchase", "import", None, 1000.5, None])
        buffer = io.BytesIO()
        wb.save(buffer)
        self.upload(buffer.getvalue(), "register.xlsx")
        self.client.post(reverse("vat:import", args=[self.ret.pk]), {"action": "apply"})
        self.ret.refresh_from_db()
        self.assertEqual((self.ret.box1_sharjah_aed, self.ret.imports_aed), (D("4000.00"), D("1000.50")))

    def test_wrong_files_and_missing_columns(self):
        r = self.upload(b"MZ\x90\x00 not a spreadsheet", "evil.exe")
        self.assertContains(self.client.get(self.ret.get_absolute_url()), "Upload a .csv or .xlsx file")
        self.upload(b"not a zip", "fake.xlsx")
        self.assertContains(self.client.get(self.ret.get_absolute_url()), "does not look like an Excel")
        self.upload("type,amount\nsale,5\n")
        self.assertContains(self.client.get(self.ret.get_absolute_url()), "Missing column")

    def test_scope_and_lock(self):
        other = VAT201Return.objects.get(client=self.c2)
        r = self.client.post(reverse("vat:import", args=[other.pk]), {"action": "check",
                                                                      "register": SimpleUploadedFile("a.csv", CSV_OK.encode())})
        self.assertEqual(r.status_code, 404)
        VAT201Return.objects.filter(pk=self.ret.pk).update(status=VAT201Return.Status.FILED_EMARATAX, emara_tax_arn="X")
        self.upload(CSV_OK)
        self.assertFalse(VATImportBatch.objects.exists())

    def test_template_download(self):
        r = self.client.get(reverse("vat:import_template"))
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"type,category,emirate,net_amount", r.content)


# ---------------------------------------------------------------------------
# Billing: credit notes, recurring invoices, receivables, statements, history
# ---------------------------------------------------------------------------
class CreditNoteTests(BaseTestCase):
    def post_note(self, invoice, lines, reason="Fee reduced as agreed", when=None):
        data = {"date": (when or TODAY).isoformat(), "reason": reason,
                "items-TOTAL_FORMS": str(len(lines)), "items-INITIAL_FORMS": "0",
                "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "50"}
        for i, (desc, cat, amount) in enumerate(lines):
            data.update({f"items-{i}-description": desc, f"items-{i}-vat_category": cat, f"items-{i}-net_amount_aed": amount})
        return self.client.post(reverse("billing:credit_note_create", args=[invoice.pk]), data)

    def test_partial_credit_reduces_balance(self):
        self.login(self.partner)
        inv = self.inv_open  # 8,500 + 425 VAT = 8,925
        r = self.post_note(inv, [("Retainer reduced", "standard", "1000")])
        note = CreditNote.objects.get(invoice=inv)
        self.assertRedirects(r, note.get_absolute_url())
        self.assertRegex(note.number, r"^CN/\d{4}/0001$")
        self.assertEqual((note.subtotal_aed, note.vat_amount_aed, note.total_amount_aed), (D("1000.00"), D("50.00"), D("1050.00")))
        inv.refresh_from_db()
        self.assertEqual(inv.credited_amount_aed, D("1050.00"))
        self.assertEqual(inv.balance_due_aed, D("7875.00"))
        self.assertTrue(inv.is_locked)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.CREDIT_NOTE_ISSUED).exists())
        # A second note continues the CN sequence, separate from invoice numbers.
        self.post_note(inv, [("More", "standard", "100")])
        self.assertEqual(CreditNote.objects.count(), 2)
        self.assertTrue(CreditNote.objects.order_by("-pk").first().number.endswith("/0002"))

    def test_cannot_credit_more_than_invoiced(self):
        self.login(self.partner)
        r = self.post_note(self.inv_open, [("Too much", "standard", "9000")])
        self.assertContains(r, "you can credit at most AED 8,500.00")
        r = self.post_note(self.inv_open, [("Wrong category", "zero", "10")])
        self.assertContains(r, "you can credit at most AED 0.00")
        self.assertFalse(CreditNote.objects.exists())

    def test_full_credit_marks_invoice_credited(self):
        self.login(self.partner)
        self.post_note(self.inv_open, [("All", "standard", "8500")])
        self.inv_open.refresh_from_db()
        self.assertEqual(self.inv_open.status, Invoice.Status.CREDITED)
        self.assertEqual(self.inv_open.balance_due_aed, D("0.00"))
        r = self.client.get(reverse("billing:credit_note_create", args=[self.inv_open.pk]))
        self.assertRedirects(r, self.inv_open.get_absolute_url())

    def test_credit_after_payment_shows_refund(self):
        self.login(self.partner)
        self.post_note(self.inv_paid, [("Refund part", "standard", "2000")])
        self.inv_paid.refresh_from_db()
        self.assertEqual(self.inv_paid.refund_due_aed, D("2100.00"))
        self.assertEqual(self.inv_paid.status, Invoice.Status.PAID)
        self.assertContains(self.client.get(self.inv_paid.get_absolute_url()), "more than is now owed")

    def test_payment_limited_to_balance_after_credit(self):
        self.login(self.partner)
        self.post_note(self.inv_open, [("Part", "standard", "8000")])
        p = PaymentReceipt(invoice=self.inv_open, amount_aed=D("600"), payment_date=TODAY, reference_number="R")
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            p.full_clean()

    def test_consultant_cannot_issue_and_cannot_see_others(self):
        self.login(self.consultant)
        self.assertEqual(self.post_note(self.inv_open, [("x", "standard", "1")]).status_code, 403)
        self.login(self.partner)
        self.post_note(self.inv_open, [("x", "standard", "1")])
        note = CreditNote.objects.get()
        self.login(self.consultant)
        self.assertEqual(self.client.get(note.get_absolute_url()).status_code, 404)

    def test_print_needs_firm_details(self):
        self.login(self.partner)
        self.post_note(self.inv_open, [("x", "standard", "1")])
        note = CreditNote.objects.get()
        with override_settings(FIRM_NAME="", FIRM_TRN="", FIRM_ADDRESS=""):
            self.assertContains(self.client.get(reverse("billing:credit_note_print", args=[note.pk])), "cannot be printed yet")
        with override_settings(FIRM_NAME="Test Firm LLC", FIRM_TRN="100000000000003", FIRM_ADDRESS="Dubai"):
            r = self.client.get(reverse("billing:credit_note_print", args=[note.pk]))
            self.assertContains(r, "TAX CREDIT NOTE")
            self.assertContains(r, self.inv_open.invoice_number)


class RecurringTests(BaseTestCase):
    def make(self, start, frequency="monthly", **kw):
        t = RecurringInvoice.objects.create(client=self.c3, name="Bookkeeping", frequency=frequency,
                                            next_issue_date=start, **kw)
        RecurringInvoiceLine.objects.create(recurring=t, description="Bookkeeping – {period}", unit_price_aed=D("2000"))
        return t

    def test_month_end_dates_do_not_drift(self):
        t = self.make(date(2026, 1, 31))
        inv = t.issue()
        self.assertEqual(inv.items.get().description, "Bookkeeping – January 2026")
        self.assertEqual(inv.total_amount_aed, D("2100.00"))
        self.assertEqual(inv.recurring, t)
        t.refresh_from_db()
        self.assertEqual(t.next_issue_date, date(2026, 2, 28))
        t.issue()
        t.refresh_from_db()
        self.assertEqual(t.next_issue_date, date(2026, 3, 31))

    def test_catch_up_stops_at_today_and_end_date(self):
        t = self.make(date(2026, 1, 1), frequency="quarterly", end_date=date(2026, 6, 30))
        issued = __import__("apps.billing.models", fromlist=["x"]).issue_due_recurring(today=date(2026, 12, 20))
        self.assertEqual([i.date for i in issued], [date(2026, 1, 1), date(2026, 4, 1)])
        self.assertEqual(issued[1].items.get().description, "Bookkeeping – Q2 2026")
        t.refresh_from_db()
        self.assertFalse(t.active)

    def test_form_list_and_issue_button(self):
        self.login(self.consultant)
        data = {"client": self.c3.pk, "name": "Retainer", "frequency": "monthly",
                "next_issue_date": TODAY.isoformat(), "end_date": "", "payment_terms_days": "15", "notes": "", "active": "on",
                "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "30",
                "items-0-description": "Retainer {period}", "items-0-quantity": "1", "items-0-unit_price_aed": "1000",
                "items-0-vat_category": "standard"}
        self.assertRedirects(self.client.post(reverse("billing:recurring_create"), data), reverse("billing:recurring_list"))
        self.assertContains(self.client.get(reverse("billing:recurring_list")), "Issue 1 due now")
        self.client.post(reverse("billing:recurring_issue"))
        inv = Invoice.objects.get(recurring__name="Retainer")
        self.assertEqual(inv.due_date, TODAY + timedelta(days=15))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.RECURRING_INVOICE_ISSUED).exists())
        # Someone else's client cannot be chosen.
        data["client"] = self.c1.pk
        self.assertEqual(self.client.post(reverse("billing:recurring_create"), data).status_code, 200)


class ReceivablesTests(BaseTestCase):
    def invoice(self, due, amount, client=None):
        inv = Invoice.objects.create(client=client or self.c3, date=due - timedelta(days=30), due_date=due)
        InvoiceItem.objects.create(invoice=inv, description="Fee", unit_price_aed=D(amount), vat_category="exempt")
        inv.recalculate()
        return inv

    def test_buckets_and_scope(self):
        self.invoice(TODAY + timedelta(days=5), "100")
        self.invoice(TODAY - timedelta(days=10), "200")
        self.invoice(TODAY - timedelta(days=45), "300")
        self.invoice(TODAY - timedelta(days=75), "400")
        old = self.invoice(TODAY - timedelta(days=200), "500")
        PaymentReceipt.objects.create(invoice=old, amount_aed=D("125"), payment_date=TODAY, reference_number="x")
        rows, totals = ageing_rows(self.consultant, TODAY)
        self.assertEqual([r["client"] for r in rows], [self.c3])
        r = rows[0]
        self.assertEqual((r["current"], r["d1_30"], r["d31_60"], r["d61_90"], r["d90"]),
                         (D("100"), D("200"), D("300"), D("400"), D("375")))
        self.assertEqual(totals["total"], D("1375"))
        self.login(self.consultant)
        page = self.client.get(reverse("billing:ageing"))
        self.assertContains(page, self.c3.legal_name)
        self.assertNotContains(page, self.c2.legal_name)
        self.assertEqual(self.client.get(reverse("billing:ageing_export")).status_code, 403)
        self.login(self.partner)
        csv_body = self.client.get(reverse("billing:ageing_export")).content.decode("utf-8-sig")
        self.assertIn(self.c2.legal_name, csv_body)

    def test_statement_running_balance(self):
        a = self.invoice(date(2026, 3, 1), "1000")    # dated 30 Jan
        b = self.invoice(date(2026, 6, 1), "2000")    # dated 2 May
        PaymentReceipt.objects.create(invoice=a, amount_aed=D("1000"), payment_date=date(2026, 3, 5), reference_number="p1")
        note = CreditNote.objects.create(invoice=b, date=date(2026, 5, 10), reason="x")
        note.items.create(description="x", vat_category="exempt", net_amount_aed=D("500"))
        note.recalculate()
        b.recalculate()
        opening, lines, closing = statement_lines(self.c3, date(2026, 3, 1), date(2026, 12, 31))
        self.assertEqual(opening, D("1000"))
        self.assertEqual([(l["kind"][:7], l["balance"]) for l in lines],
                         [("Payment", D("0")), ("Tax inv", D("2000")), ("Credit ", D("1500"))])
        self.assertEqual(closing, D("1500"))
        self.login(self.consultant)
        r = self.client.get(reverse("billing:statement", args=[self.c3.pk]), {"from": "2026-03-01", "to": "2026-12-31", "print": "1"})
        self.assertContains(r, "STATEMENT OF ACCOUNT")
        self.assertEqual(self.client.get(reverse("billing:statement", args=[self.c1.pk])).status_code, 404)


class HistoryTests(BaseTestCase):
    def test_client_edit_shows_who_changed_what(self):
        self.login(self.partner)
        self.c3.phone = "+971 4 000 0000"
        self.c3.save()
        r = self.client.get(self.c3.get_absolute_url())
        self.assertContains(r, "Change history")
        self.assertContains(r, "+971 4 000 0000")

    def test_daily_status_refresh_adds_no_history(self):
        before = self.inv_open.history.count()
        call_command("refresh_invoice_status", stdout=StringIO())
        call_command("refresh_invoice_status", stdout=StringIO())
        self.assertLessEqual(self.inv_open.history.count(), before + 1)


class NewPagesSmokeTests(BaseTestCase):
    def test_every_new_page_opens(self):
        self.login(self.admin)
        urls = [
            reverse("compliance:calendar"), reverse("compliance:calendar") + "?days=365&mine=1&kind=VAT+return",
            reverse("compliance:einvoicing"), reverse("compliance:search") + "?q=Al",
            reverse("billing:credit_note_list"), reverse("billing:credit_note_create", args=[self.inv_open.pk]),
            reverse("billing:credit_note_create", args=[self.inv_open.pk]) + "?full=1",
            reverse("billing:recurring_list"), reverse("billing:recurring_create"), reverse("billing:ageing"),
            reverse("billing:statement", args=[self.c1.pk]), reverse("accounts:profile"),
            reverse("reports:dashboard"), self.c1.get_absolute_url(), self.vat_draft.get_absolute_url(),
            self.ct_qfzp.get_absolute_url(), self.inv_open.get_absolute_url(), reverse("accounts:password_reset"),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_overdue_ct_filing_shows_penalty(self):
        CorporateTaxFiling.objects.filter(pk=self.ct_qfzp.pk).update(statutory_due_date=TODAY - timedelta(days=40))
        self.login(self.admin)
        self.assertContains(self.client.get(self.ct_qfzp.get_absolute_url()), "Past the filing deadline")


# ---------------------------------------------------------------------------
# Moving an installation (Windows PC → web server)
# ---------------------------------------------------------------------------
import hashlib  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402

from apps.core import transfer  # noqa: E402
from apps.documents.models import ClientDocument  # noqa: E402


class TransferTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.media = self.tmp / "media"
        self.media.mkdir()
        self.override = override_settings(MEDIA_ROOT=str(self.media))
        self.override.enable()
        data = b"%PDF-1.4\nexport test\n%%EOF\n"
        doc = ClientDocument(client=self.c1, title="Licence", uploaded_by=self.admin, original_filename="l.pdf",
                             file_size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                             category=ClientDocument._meta.get_field("category").choices[0][0])
        from django.core.files.base import ContentFile

        doc.document_file.save("l.pdf", ContentFile(data), save=False)
        doc.save()
        self.doc_path = doc.document_file.name
        self.bundle = self.tmp / "export.zip"
        self.manifest = transfer.export_bundle(self.bundle)

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()

    def wipe_to_new_install(self):
        transfer.empty_database()
        shutil.rmtree(self.media)
        self.media.mkdir()
        User.objects.create_superuser("serveradmin", "s@example.com", PASSWORD)

    def test_round_trip_keeps_records_documents_and_audit_chain(self):
        counts = self.manifest["counts"]
        self.assertEqual(self.manifest["files"][0]["path"], self.doc_path)
        self.wipe_to_new_install()
        transfer.import_bundle(self.bundle)
        self.assertEqual(Client.objects.count(), counts["clients"])
        self.assertEqual(Invoice.objects.count(), counts["invoices"])
        self.assertTrue((self.media / self.doc_path).exists())
        self.assertFalse(User.objects.filter(username="serveradmin").exists())
        self.assertTrue(User.objects.get(username="consultant").check_password(PASSWORD))
        call_command("verify_audit_log", stdout=StringIO())
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.SYSTEM_IMPORTED).exists())
        # Two-factor devices are left behind by default.
        from django_otp.plugins.otp_totp.models import TOTPDevice

        self.assertFalse(TOTPDevice.objects.exists())

    def test_refuses_a_server_that_already_has_clients(self):
        with self.assertRaisesRegex(transfer.TransferError, "already holds client records"):
            transfer.import_bundle(self.bundle)

    def test_damaged_or_tampered_files_are_refused(self):
        self.wipe_to_new_install()
        tampered = self.tmp / "tampered.zip"
        with zipfile.ZipFile(self.bundle) as src, zipfile.ZipFile(tampered, "w") as dst:
            for item in src.infolist():
                data = src.read(item)
                if item.filename == "data.xml":
                    data = data.replace(b"Falcon", b"Fakeco")
                dst.writestr(item, data)
        with self.assertRaisesRegex(transfer.TransferError, "damaged"):
            transfer.import_bundle(tampered)
        evil = self.tmp / "evil.zip"
        with zipfile.ZipFile(self.bundle) as src, zipfile.ZipFile(evil, "w") as dst:
            for item in src.infolist():
                dst.writestr(item, src.read(item))
            dst.writestr("media/../../outside.txt", b"x")
        with self.assertRaisesRegex(transfer.TransferError, "Unexpected file"):
            transfer.import_bundle(evil)
        self.assertFalse((self.tmp / "outside.txt").exists())
        self.assertEqual(Client.objects.count(), 0)  # nothing loaded
        with self.assertRaisesRegex(transfer.TransferError, "not a Trackwise export"):
            transfer.import_bundle(self._not_zip())

    def _not_zip(self):
        path = self.tmp / "plain.zip"
        path.write_bytes(b"hello")
        return path

    def test_web_page_admin_only_and_only_on_new_install(self):
        self.login(self.partner)
        self.assertEqual(self.client.get(reverse("system_import")).status_code, 403)
        self.login(self.admin)
        self.assertContains(self.client.get(reverse("system_import")), "already holds client records")
        self.wipe_to_new_install()
        admin = User.objects.get(username="serveradmin")
        self.login(admin)
        with open(self.bundle, "rb") as handle:
            r = self.client.post(reverse("system_import"), {"bundle": handle, "confirm": "nope"})
        self.assertContains(r, "type IMPORT")
        with open(self.bundle, "rb") as handle:
            r = self.client.post(reverse("system_import"), {"bundle": handle, "confirm": "IMPORT"})
        self.assertRedirects(r, reverse("accounts:login") + "?imported=1", fetch_redirect_response=False)
        self.assertTrue(Client.objects.filter(pk=self.c1.pk).exists())
        self.assertContains(self.client_class().get(reverse("accounts:login") + "?imported=1"), "Data imported")

    def test_commands(self):
        out = StringIO()
        call_command("export_for_server", "--output", str(self.tmp / "cmd.zip"), stdout=out)
        self.assertIn("Treat this file as confidential", out.getvalue())
        self.wipe_to_new_install()
        out = StringIO()
        call_command("import_from_export", str(self.tmp / "cmd.zip"), "--yes", stdout=out)
        self.assertIn("audit log verifies", out.getvalue())
