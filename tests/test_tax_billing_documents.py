"""VAT and Corporate Tax rules, invoices and payments, private documents, and every page."""
import io
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client as HttpClient
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import AuditLog
from apps.billing.models import Invoice, InvoiceItem, PaymentReceipt
from apps.clients.models import Client
from apps.corporatetax.models import CorporateTaxFiling
from apps.documents.models import ClientDocument
from apps.vat.models import VAT201Return

from .helpers import BaseTestCase, make_user

D = Decimal


class VATTests(BaseTestCase):
    def make(self, **kw):
        base = dict(client=self.c3, tax_period="T", period_start=date(2026, 1, 1), period_end=date(2026, 3, 31))
        base.update(kw)
        return VAT201Return.objects.create(**base)

    def test_output_vat_always_follows_supplies(self):
        v = self.make(box1_dubai_aed=D("100000"))
        self.assertEqual(v.standard_rated_vat_aed, D("5000.00"))
        v.box1_dubai_aed = D("200000")
        v.save()
        self.assertEqual(v.standard_rated_vat_aed, D("10000.00"))

    def test_reverse_charge_nets_to_zero_when_fully_recoverable(self):
        v = self.make(reverse_charge_supplies_aed=D("100000"))
        self.assertEqual((v.total_output_vat_aed, v.total_input_vat_aed, v.net_vat_due_aed), (D("5000.00"), D("5000.00"), D("0.00")))

    def test_partial_recovery_of_reverse_charge(self):
        v = self.make(reverse_charge_supplies_aed=D("100000"), reverse_charge_recoverable_percent=D("40"))
        self.assertEqual(v.net_vat_due_aed, D("3000.00"))

    def test_due_date_is_28_days_after_period_end(self):
        self.assertEqual(self.make().due_date, date(2026, 4, 28))

    def test_overlapping_periods_rejected(self):
        self.make()
        v = VAT201Return(client=self.c3, tax_period="dup", period_start=date(2026, 3, 1), period_end=date(2026, 5, 31))
        with self.assertRaises(ValidationError):
            v.full_clean()


class CorporateTaxTests(BaseTestCase):
    def make(self, save=True, **kw):
        base = dict(client=self.c3, financial_year_label="FY", period_start=date(2025, 1, 1), period_end=date(2025, 12, 31),
                    total_revenue_aed=D("5000000"))
        base.update(kw)
        f = CorporateTaxFiling(**base)
        if save:
            f.full_clean()
            f.save()
        return f

    def test_standard_rate(self):
        f = self.make(accounting_net_profit_aed=D("1000000"))
        self.assertEqual(f.tax_liability_aed, D("56250.00"))
        self.assertEqual(f.statutory_due_date, date(2026, 9, 30))

    def test_losses_capped_at_75_percent(self):
        f = self.make(accounting_net_profit_aed=D("1000000"), tax_losses_brought_forward_aed=D("2000000"))
        self.assertEqual(f.tax_losses_utilised_aed, D("750000.00"))
        self.assertEqual(f.tax_losses_carried_forward_aed, D("1250000.00"))
        self.assertEqual(f.tax_liability_aed, D("0.00"))  # 250,000 left is below 375,000

    def test_loss_year_carries_loss_forward(self):
        f = self.make(accounting_net_profit_aed=D("-300000"), tax_losses_brought_forward_aed=D("100000"))
        self.assertEqual((f.tax_liability_aed, f.tax_losses_carried_forward_aed), (D("0.00"), D("400000.00")))

    def test_sbr_applies_when_eligible(self):
        f = self.make(total_revenue_aed=D("2500000"), accounting_net_profit_aed=D("900000"), sbr_relief_elected=True,
                      period_start=date(2026, 1, 1), period_end=date(2026, 12, 31))
        self.assertEqual((f.tax_liability_aed, f.tax_regime_applied), (D("0.00"), "Small Business Relief"))

    def test_sbr_rejected_above_3m_revenue(self):
        with self.assertRaises(ValidationError):
            self.make(total_revenue_aed=D("3500000"), accounting_net_profit_aed=D("900000"), sbr_relief_elected=True)

    def test_sbr_rejected_after_2029(self):
        with self.assertRaises(ValidationError):
            self.make(total_revenue_aed=D("1000000"), accounting_net_profit_aed=D("2000000"), sbr_relief_elected=True,
                      period_start=date(2030, 1, 1), period_end=date(2030, 12, 31))

    def test_sbr_rejected_if_an_earlier_period_exceeded_3m(self):
        self.make(total_revenue_aed=D("4000000"), accounting_net_profit_aed=D("10"))
        with self.assertRaises(ValidationError):
            self.make(total_revenue_aed=D("1000000"), accounting_net_profit_aed=D("10"), sbr_relief_elected=True,
                      period_start=date(2026, 1, 1), period_end=date(2026, 12, 31))

    def test_qfzp_pays_9_percent_on_non_qualifying_income_without_band(self):
        f = self.make(client=self.c2, accounting_net_profit_aed=D("950000"), qualifying_free_zone_person=True,
                      total_revenue_aed=D("4100000"), qfzp_non_qualifying_revenue_aed=D("120000"),
                      qfzp_non_qualifying_income_aed=D("40000"), period_start=date(2026, 1, 1), period_end=date(2026, 12, 31))
        self.assertTrue(f.qfzp_de_minimis_met)
        self.assertEqual(f.tax_liability_aed, D("3600.00"))

    def test_qfzp_failing_de_minimis_is_taxed_normally(self):
        f = self.make(client=self.c2, accounting_net_profit_aed=D("950000"), qualifying_free_zone_person=True,
                      total_revenue_aed=D("4100000"), qfzp_non_qualifying_revenue_aed=D("500000"),
                      period_start=date(2026, 1, 1), period_end=date(2026, 12, 31))
        self.assertFalse(f.qfzp_de_minimis_met)
        self.assertEqual(f.tax_liability_aed, D("51750.00"))  # 9% of (950,000 - 375,000)

    def test_qfzp_cannot_elect_sbr_or_be_mainland(self):
        with self.assertRaises(ValidationError):
            self.make(client=self.c2, qualifying_free_zone_person=True, sbr_relief_elected=True, total_revenue_aed=D("1000000"),
                      period_start=date(2026, 1, 1), period_end=date(2026, 12, 31))
        with self.assertRaises(ValidationError):
            self.make(qualifying_free_zone_person=True)

    def test_edit_and_save_ct_filing_through_the_page(self):
        self.login(self.partner)
        r = self.client.post(reverse("corporatetax:update", args=[self.ct_qfzp.pk]),
                             self.ct_data(client=self.c2.pk, qualifying_free_zone_person="on", total_revenue_aed="4100000",
                                          qfzp_non_qualifying_revenue_aed="120000", qfzp_non_qualifying_income_aed="40000",
                                          accounting_net_profit_aed="950000"), follow=True)
        self.assertEqual(r.status_code, 200)
        self.ct_qfzp.refresh_from_db()
        self.assertEqual(self.ct_qfzp.tax_liability_aed, D("3600.00"))


class InvoiceTests(BaseTestCase):
    def test_totals_come_from_lines(self):
        self.login(self.consultant)
        r = self.client.post(reverse("billing:invoice_create"), self.invoice_data([
            ("VAT return", "1", "10000", "standard"), ("Export advisory", "2", "1000", "zero")]))
        inv = Invoice.objects.get(client=self.c3)
        self.assertRedirects(r, reverse("billing:invoice_detail", args=[inv.pk]), fetch_redirect_response=False)
        self.assertEqual((inv.subtotal_aed, inv.vat_amount_aed, inv.total_amount_aed), (D("12000.00"), D("500.00"), D("12500.00")))

    def test_posted_totals_are_ignored(self):
        self.login(self.consultant)
        self.client.post(reverse("billing:invoice_create"), self.invoice_data(
            [("Work", "1", "10000", "standard")], total_amount_aed="0", vat_amount_aed="999"))
        inv = Invoice.objects.get(client=self.c3)
        self.assertEqual(inv.total_amount_aed, D("10500.00"))

    def test_numbers_are_sequential_per_year_and_never_reused(self):
        self.login(self.consultant)
        for _ in range(2):
            self.client.post(reverse("billing:invoice_create"), self.invoice_data([("Work", "1", "100", "standard")]))
        numbers = list(Invoice.objects.filter(client=self.c3).order_by("pk").values_list("invoice_number", flat=True))
        self.assertEqual(len(set(numbers)), 2)
        self.assertTrue(all(n.startswith("TTC/2026/") for n in numbers))
        nxt = Invoice.objects.create(client=self.c3, date=date(2027, 1, 2), due_date=date(2027, 1, 20))
        self.assertEqual(nxt.invoice_number, "TTC/2027/0001")

    def test_payment_takes_client_from_invoice(self):
        self.login(self.admin)
        self.client.post(reverse("billing:payment_record"), {"invoice": self.inv_open.pk, "amount_aed": "100",
                                                             "payment_date": "2026-12-01", "payment_method": "Bank Transfer",
                                                             "reference_number": "R1", "notes": "", "client": self.c1.pk})
        p = PaymentReceipt.objects.get(reference_number="R1")
        self.assertEqual(p.client, self.c2)

    def test_negative_zero_and_over_payments_rejected(self):
        self.login(self.admin)
        for amount in ("-5000", "0", "999999"):
            self.client.post(reverse("billing:payment_record"), {"invoice": self.inv_open.pk, "amount_aed": amount,
                                                                 "payment_date": "2026-12-01", "payment_method": "Cash",
                                                                 "reference_number": "R" + amount, "notes": ""})
        self.assertFalse(PaymentReceipt.objects.filter(invoice=self.inv_open).exists())

    def test_deleting_payment_updates_invoice(self):
        self.inv_paid.payments.get().delete()
        self.inv_paid.refresh_from_db()
        self.assertEqual(self.inv_paid.paid_amount_aed, D("0.00"))
        self.assertNotEqual(self.inv_paid.status, Invoice.Status.PAID)

    def test_overdue_status(self):
        self.inv_open.due_date = timezone.localdate() - timedelta(days=1)
        self.inv_open.save()
        self.inv_open.recalculate()
        self.assertEqual(self.inv_open.status, Invoice.Status.OVERDUE)
        self.assertEqual(self.inv_open.display_status, Invoice.Status.OVERDUE)

    def test_invoice_locked_after_payment_and_cancel_rules(self):
        self.login(self.partner)
        r = self.client.get(reverse("billing:invoice_update", args=[self.inv_paid.pk]))
        self.assertRedirects(r, reverse("billing:invoice_detail", args=[self.inv_paid.pk]), fetch_redirect_response=False)
        self.client.post(reverse("billing:invoice_cancel", args=[self.inv_open.pk]), {"reason": "Issued in error"})
        self.inv_open.refresh_from_db()
        self.assertEqual(self.inv_open.status, Invoice.Status.CANCELLED)
        pay = PaymentReceipt(invoice=self.inv_open, amount_aed=D("10"), payment_date=date(2026, 12, 1), reference_number="x")
        with self.assertRaises(ValidationError):
            pay.full_clean()

    def test_print_refuses_without_firm_details_and_hides_unregistered_trn(self):
        self.login(self.admin)
        r = self.client.get(reverse("billing:invoice_print", args=[self.inv_open.pk]))
        self.assertContains(r, "cannot be printed yet")
        with override_settings(FIRM_NAME="Test Firm LLC", FIRM_ADDRESS="Dubai", FIRM_TRN="100000000000003"):
            r = self.client.get(reverse("billing:invoice_print", args=[self.inv_open.pk]))
        self.assertContains(r, "TRN: 100000000000003")
        self.assertContains(r, "TAX INVOICE")


PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


class DocumentTests(BaseTestCase):
    def upload(self, name, content, client_pk=None):
        return self.client.post(reverse("documents:upload"), {
            "client": client_pk or self.c3.pk, "title": name, "category": "Trade License", "financial_year": "FY 2026",
            "description": "", "document_file": SimpleUploadedFile(name, content)})

    def test_rejects_wrong_types_and_disguised_files(self):
        self.login(self.consultant)
        self.upload("kyc.html", b"<script>alert(1)</script>")
        self.upload("fake.pdf", b"MZ\x90\x00 not a pdf")
        self.assertFalse(ClientDocument.objects.exists())

    def test_valid_upload_is_private_and_download_is_audited(self):
        self.login(self.consultant)
        self.upload("licence.pdf", PDF)
        doc = ClientDocument.objects.get()
        self.assertTrue(doc.document_file.name.startswith(f"client_vault/{self.c3.pk}/"))
        self.assertNotIn("licence", doc.document_file.name)
        self.assertEqual(len(doc.sha256), 64)
        r = self.client.get(reverse("documents:download", args=[doc.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment; filename="licence.pdf"', r["Content-Disposition"])
        self.assertEqual(b"".join(r.streaming_content), PDF)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DOCUMENT_DOWNLOADED, resource_id=str(doc.pk)).exists())
        self.assertEqual(HttpClient().get(reverse("documents:download", args=[doc.pk])).status_code, 302)
        other = HttpClient()
        self.login(make_user("outsider", "CONSULTANT"), other)  # not assigned to this client
        self.assertEqual(other.get(reverse("documents:download", args=[doc.pk])).status_code, 404)
        doc.document_file.delete(save=False)

    def test_client_with_documents_cannot_be_deleted(self):
        c = Client.objects.create(legal_name="Docs Only LLC", contact_person="x", phone="1", email="d@x.ae",
                                  physical_address="Dubai", trn="")
        ClientDocument.objects.create(client=c, title="Licence", category="Trade License")
        self.login(self.admin)
        self.client.post(reverse("clients:delete", args=[c.pk]))
        self.assertTrue(Client.objects.filter(pk=c.pk).exists())


class DataIntegrityTests(BaseTestCase):
    def test_duplicate_trn_rejected(self):
        self.login(self.admin)
        r = self.client.post(reverse("clients:create"), {
            "legal_name": "Clone LLC", "trn": self.c1.trn, "corporate_tax_trn": "", "trade_license_no": "CN-9",
            "licensing_authority": "DED Dubai", "jurisdiction": "Mainland", "emirate": "Dubai", "entity_type": "LLC",
            "fy_end_date": "December 31", "vat_filing_frequency": "Quarterly", "ct_tax_rate": "Standard 9%",
            "contact_person": "x", "phone": "+971 4 000 0000", "email": "clone@example.com",
            "physical_address": "Dubai", "status": "Active"})
        self.assertEqual(Client.objects.filter(trn=self.c1.trn).count(), 1)
        self.assertContains(r, "already has this TRN")

    def test_vat_registered_client_needs_valid_trn(self):
        self.login(self.admin)
        self.client.post(reverse("clients:create"), {
            "legal_name": "No TRN LLC", "trn": "", "is_vat_registered": "on", "trade_license_no": "CN-9",
            "licensing_authority": "DED Dubai", "jurisdiction": "Mainland", "emirate": "Dubai", "entity_type": "LLC",
            "fy_end_date": "December 31", "vat_filing_frequency": "Quarterly", "ct_tax_rate": "Standard 9%",
            "contact_person": "x", "phone": "1", "email": "n@example.com", "physical_address": "Dubai", "status": "Active"})
        self.assertFalse(Client.objects.filter(legal_name="No TRN LLC").exists())


class PageSmokeTests(BaseTestCase):
    def test_every_page_loads_for_each_role(self):
        common = [("reports:dashboard",), ("reports:summary",), ("clients:list",), ("clients:detail", self.c3.pk),
                  ("vat:dashboard",), ("vat:create",), ("corporatetax:dashboard",), ("corporatetax:create",),
                  ("billing:invoice_list",), ("documents:list",), ("accounts:profile",), ("accounts:password_change",)]
        records = [("clients:detail", self.c1.pk), ("vat:detail", self.vat_draft.pk), ("vat:detail", self.vat_filed.pk),
                   ("vat:update", self.vat_draft.pk), ("corporatetax:detail", self.ct_qfzp.pk),
                   ("corporatetax:update", self.ct_qfzp.pk), ("billing:invoice_detail", self.inv_open.pk),
                   ("billing:invoice_print", self.inv_open.pk), ("billing:invoice_update", self.inv_open.pk),
                   ("billing:invoice_create",), ("billing:payment_record",), ("clients:create",),
                   ("clients:update", self.c1.pk)]
        admin_only = [("clients:delete", self.c1.pk), ("accounts:user_list",), ("accounts:user_create",),
                      ("accounts:user_edit", self.consultant.pk), ("accounts:audit_logs",),
                      ("accounts:two_factor_backup_codes",)]
        plan = ((self.admin, common + records + admin_only), (self.partner, common + records),
                (self.consultant, common + [("clients:update", self.c3.pk), ("billing:invoice_create",)]),
                (self.auditor, common))
        for user, names in plan:
            client = self.login(user, HttpClient())
            for name, *args in names:
                r = client.get(reverse(name, args=args))
                self.assertEqual(r.status_code, 200, f"{user.username} {name} -> {r.status_code}")

    def test_save_vat_edit_works(self):
        self.login(self.partner)
        r = self.client.post(reverse("vat:update", args=[self.vat_draft.pk]),
                             self.vat_data(client=self.c2.pk, period_start="2026-07-01", period_end="2026-09-30"), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Q4 2026")
