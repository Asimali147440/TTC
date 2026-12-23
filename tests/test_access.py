"""Role permissions, client scoping, the JSON API and exports."""
from django.test import Client as HttpClient
from django.test import override_settings
from django.urls import reverse
from django.utils.html import escape

from apps.accounts.models import AuditLog
from apps.clients.models import Client
from apps.vat.models import VAT201Return

from .helpers import BaseTestCase


class AnonymousAccessTests(BaseTestCase):
    def test_every_page_requires_login(self):
        for url in ["/dashboard/", "/clients/", f"/clients/{self.c1.pk}/", "/vat/", "/corporate-tax/",
                    "/billing/invoices/", "/documents/", "/accounts/users/", "/accounts/audit-logs/",
                    "/dashboard/export/clients-csv/"]:
            r = HttpClient().get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/accounts/login/", r["Location"], url)

    def test_api_refuses_anonymous_read_edit_archive_delete(self):
        anon = HttpClient(enforce_csrf_checks=True)
        anon.get(reverse("accounts:login"))
        token = anon.cookies["csrftoken"].value
        victim = Client.objects.create(legal_name="No Records LLC", contact_person="x", phone="1", email="v@x.ae",
                                       physical_address="Dubai", trn="")
        self.assertEqual(anon.get("/clients/api/").status_code, 401)
        self.assertEqual(anon.delete(f"/clients/api/{victim.pk}/", HTTP_X_CSRFTOKEN=token).status_code, 401)
        self.assertEqual(anon.post(f"/clients/api/{self.c1.pk}/archive/", HTTP_X_CSRFTOKEN=token).status_code, 401)
        self.assertEqual(anon.put(f"/clients/api/{self.c1.pk}/", data={"email": "evil@example.com"},
                                  content_type="application/json", HTTP_X_CSRFTOKEN=token).status_code, 401)
        self.assertTrue(Client.objects.filter(pk=victim.pk).exists())
        self.c1.refresh_from_db()
        self.assertEqual((self.c1.status, self.c1.email), ("Active", "finance@albustanlogistics.ae"))

    def test_private_media_url_is_not_served(self):
        self.assertEqual(HttpClient().get("/media/client_vault/x.pdf").status_code, 404)


class ScopingTests(BaseTestCase):
    def test_consultant_sees_only_assigned_clients(self):
        self.login(self.consultant)
        r = self.client.get(reverse("clients:list"))
        self.assertContains(r, escape(self.c3.legal_name))
        self.assertNotContains(r, escape(self.c1.legal_name))
        self.assertEqual(self.client.get(reverse("clients:detail", args=[self.c1.pk])).status_code, 404)
        self.assertEqual(self.client.get(f"/clients/api/{self.c1.pk}/").status_code, 404)
        api = self.client.get("/clients/api/").json()
        self.assertEqual([c["id"] for c in api["clients"]], [self.c3.pk])
        self.assertEqual(self.client.get(reverse("vat:detail", args=[self.vat_filed.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("billing:invoice_detail", args=[self.inv_paid.pk])).status_code, 404)

    def test_partner_sees_everything(self):
        self.login(self.partner)
        r = self.client.get(reverse("clients:list"))
        for c in (self.c1, self.c2, self.c3):
            self.assertContains(r, escape(c.legal_name))

    @override_settings(RESTRICT_CLIENT_ACCESS_TO_ASSIGNED=False)
    def test_scoping_can_be_switched_off(self):
        self.login(self.consultant)
        self.assertEqual(self.client.get(reverse("clients:detail", args=[self.c1.pk])).status_code, 200)

    def test_consultant_cannot_pick_someone_elses_client_in_forms(self):
        self.login(self.consultant)
        r = self.client.post(reverse("vat:create"), self.vat_data(client=self.c1.pk))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(VAT201Return.objects.filter(client=self.c1, tax_period="Q4 2026").exists())

    def test_new_client_from_consultant_is_assigned_to_them(self):
        self.login(self.consultant)
        self.client.post(reverse("clients:create"), {
            "legal_name": "Own Client LLC", "trn": "", "corporate_tax_trn": "", "trade_license_no": "CN-77",
            "licensing_authority": "DED Dubai", "jurisdiction": "Mainland", "emirate": "Dubai", "entity_type": "LLC",
            "fy_end_date": "December 31", "vat_filing_frequency": "Quarterly", "ct_tax_rate": "Standard 9%",
            "contact_person": "x", "phone": "+971 4 000 0000", "email": "own@example.com",
            "physical_address": "Dubai", "status": "Active", "assigned_consultant": self.admin.pk})
        self.assertEqual(Client.objects.get(legal_name="Own Client LLC").assigned_consultant, self.consultant)


class RolePermissionTests(BaseTestCase):
    def test_admin_only_pages_refuse_others_and_log_it(self):
        self.login(self.consultant)
        for name in ("accounts:user_list", "accounts:audit_logs", "reports:export_clients_csv", "reports:export_vat_csv"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.ACCESS_DENIED, user=self.consultant).count(), 4)

    def test_only_admin_can_delete_a_client(self):
        empty = Client.objects.create(legal_name="Empty LLC", contact_person="x", phone="1", email="e@x.ae",
                                      physical_address="Dubai", trn="", assigned_consultant=self.consultant)
        self.login(self.consultant)
        self.assertEqual(self.client.post(reverse("clients:delete", args=[empty.pk])).status_code, 403)
        self.login(self.admin)
        self.client.post(reverse("clients:delete", args=[empty.pk]))
        self.assertFalse(Client.objects.filter(pk=empty.pk).exists())

    def test_auditor_cannot_edit_clients_or_billing(self):
        self.login(self.auditor)
        self.assertEqual(self.client.get(reverse("clients:create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("billing:invoice_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("vat:create")).status_code, 200)

    def test_staff_cannot_approve_or_file_returns(self):
        self.login(self.auditor)
        self.client.post(reverse("vat:create"), self.vat_data(status="Partner Approved"))
        self.assertFalse(VAT201Return.objects.filter(tax_period="Q4 2026").exists())

    def test_partner_approval_is_recorded(self):
        self.login(self.partner)
        self.client.post(reverse("vat:create"), self.vat_data(status="Partner Approved"))
        ret = VAT201Return.objects.get(tax_period="Q4 2026")
        self.assertEqual((ret.approved_by, ret.prepared_by), (self.partner, self.partner))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.RETURN_APPROVED, resource_id=str(ret.pk)).exists())

    def test_filed_return_is_locked_until_admin_reopens(self):
        self.login(self.partner)
        r = self.client.get(reverse("vat:update", args=[self.vat_filed.pk]))
        self.assertRedirects(r, reverse("vat:detail", args=[self.vat_filed.pk]), fetch_redirect_response=False)
        self.assertEqual(self.client.post(reverse("vat:reopen", args=[self.vat_filed.pk]), {"reason": "x"}).status_code, 403)
        self.login(self.admin)
        self.client.post(reverse("vat:reopen", args=[self.vat_filed.pk]), {"reason": "Voluntary disclosure"})
        self.vat_filed.refresh_from_db()
        self.assertEqual(self.vat_filed.status, VAT201Return.Status.PARTNER_APPROVED)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.RETURN_REOPENED).exists())

    def test_filing_requires_reference(self):
        self.login(self.partner)
        self.client.post(reverse("vat:create"), self.vat_data(status="Filed (EmaraTax)", emara_tax_arn=""))
        self.assertFalse(VAT201Return.objects.filter(tax_period="Q4 2026").exists())


class ApiTests(BaseTestCase):
    def test_create_update_archive_delete_as_admin(self):
        self.login(self.admin)
        r = self.client.post("/clients/api/", data={"legalName": "API LLC", "trn": "100111222333444", "tradeLicenseNo": "CN-1",
                                                    "contactPerson": "x", "phone": "1", "email": "api@example.com",
                                                    "physicalAddress": "Dubai"}, content_type="application/json")
        self.assertEqual(r.status_code, 201, r.content)
        pk = r.json()["client"]["id"]
        r = self.client.put(f"/clients/api/{pk}/", data={"email": "new@example.com"}, content_type="application/json")
        self.assertEqual(r.json()["client"]["email"], "new@example.com")
        self.assertEqual(self.client.post(f"/clients/api/{pk}/archive/").json()["client"]["status"], "Archived")
        self.assertEqual(self.client.delete(f"/clients/api/{pk}/").status_code, 200)

    def test_api_validates_like_the_form(self):
        self.login(self.admin)
        r = self.client.post("/clients/api/", data={"legalName": "Bad", "trn": "12345", "isVatRegistered": True},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("trn", r.json()["fields"])

    def test_api_delete_refused_for_client_with_records(self):
        self.login(self.admin)
        r = self.client.delete(f"/clients/api/{self.c1.pk}/")
        self.assertEqual(r.status_code, 409)

    def test_api_consultant_cannot_delete(self):
        self.login(self.consultant)
        self.assertEqual(self.client.delete(f"/clients/api/{self.c3.pk}/").status_code, 403)

    @override_settings(API_RATE_LIMIT_PER_MINUTE=3)
    def test_api_rate_limit(self):
        self.login(self.consultant)
        codes = [self.client.get("/clients/api/").status_code for _ in range(4)]
        self.assertEqual(codes, [200, 200, 200, 429])

    def test_api_query_count_is_constant(self):
        for i in range(30):
            Client.objects.create(legal_name=f"Perf {i}", contact_person="x", phone="1", email=f"p{i}@x.ae",
                                  physical_address="Dubai", trn="")
        self.login(self.admin)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            self.client.get("/clients/api/")
        self.assertLess(len(ctx), 15)


class ExportTests(BaseTestCase):
    def test_csv_neutralises_formulas_and_is_logged(self):
        Client.objects.create(legal_name='=HYPERLINK("http://evil.example","x")', contact_person="x", phone="1",
                              email="f@x.ae", physical_address="Dubai", trn="")
        self.login(self.partner)
        body = self.client.get(reverse("reports:export_clients_csv")).content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", body)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.DATA_EXPORTED, user=self.partner).exists())
