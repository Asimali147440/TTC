"""Authentication, two-factor, lockout, sessions, headers, audit trail."""
import time

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client as HttpClient
from django.test import override_settings
from django.urls import reverse
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import AuditLog, User

from .helpers import PASSWORD, BaseTestCase, totp_code


class LoginAndLockoutTests(BaseTestCase):
    def test_login_by_username_and_by_email(self):
        for name in ("consultant", "consultant@example.com"):
            c = HttpClient()
            r = c.post(reverse("accounts:login"), {"username": name, "password": PASSWORD})
            self.assertEqual(r.status_code, 302, name)

    def test_lockout_after_five_failures_even_with_right_password(self):
        c = HttpClient()
        for _ in range(5):
            c.post(reverse("accounts:login"), {"username": "consultant", "password": "wrong-password"})
        r = c.post(reverse("accounts:login"), {"username": "consultant", "password": PASSWORD})
        self.assertEqual(r.status_code, 429)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.ACCOUNT_LOCKED).exists())
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED).count() >= 5, True)

    def test_error_message_does_not_reveal_which_part_was_wrong(self):
        r = HttpClient().post(reverse("accounts:login"), {"username": "nobody", "password": "x"})
        self.assertContains(r, "Incorrect username/email or password.")
        self.assertNotContains(r, "create_admin_windows")


class TwoFactorTests(BaseTestCase):
    def test_admin_without_authenticator_is_sent_to_setup(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("clients:list"))
        self.assertRedirects(r, reverse("accounts:two_factor_setup") + "?next=%2Fclients%2F", fetch_redirect_response=False)

    def test_consultant_without_authenticator_is_not_forced(self):
        self.client.force_login(self.consultant)
        self.assertEqual(self.client.get(reverse("clients:list")).status_code, 200)

    def test_setup_flow_issues_backup_codes(self):
        self.client.force_login(self.partner)
        self.client.get(reverse("accounts:two_factor_setup"))
        device = TOTPDevice.objects.get(user=self.partner, confirmed=False)
        r = self.client.post(reverse("accounts:two_factor_setup"), {"otp_token": totp_code(device)})
        self.assertContains(r, "Backup codes")
        device.refresh_from_db()
        self.assertTrue(device.confirmed)
        self.assertEqual(self.client.get(reverse("clients:list")).status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.TWO_FACTOR_ENABLED, user=self.partner).exists())

    def test_user_with_device_must_verify_and_is_logged_out_after_5_wrong_codes(self):
        device = TOTPDevice.objects.create(user=self.consultant, name="phone", confirmed=True)
        self.client.force_login(self.consultant)
        r = self.client.get(reverse("clients:list"))
        self.assertTrue(r["Location"].startswith(reverse("accounts:two_factor_verify")))
        for _ in range(5):
            r = self.client.post(reverse("accounts:two_factor_verify"), {"otp_token": "000000"})
        self.assertRedirects(r, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", self.client.session)
        # A correct code works after signing in again
        self.client.force_login(self.consultant)
        device.refresh_from_db()
        device.throttle_reset()
        r = self.client.post(reverse("accounts:two_factor_verify"), {"otp_token": totp_code(device), "next": "/clients/"})
        self.assertRedirects(r, "/clients/", fetch_redirect_response=False)

    def test_admin_can_reset_someone_elses_two_factor(self):
        TOTPDevice.objects.create(user=self.consultant, name="phone", confirmed=True)
        self.login(self.admin)
        self.client.post(reverse("accounts:user_reset_2fa", args=[self.consultant.pk]))
        self.assertFalse(TOTPDevice.objects.filter(user=self.consultant).exists())
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.TWO_FACTOR_RESET).exists())

    def test_admin_cannot_demote_or_deactivate_self(self):
        self.login(self.admin)
        self.client.post(reverse("accounts:user_edit", args=[self.admin.pk]), {
            "first_name": "Ada", "last_name": "", "email": "admin@example.com", "role": "AUDITOR",
            "employee_id": "", "phone_number": "", "fta_agent_number": "", "is_active_consultant": "on"})
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, User.Role.ADMIN)


class SessionAndHeaderTests(BaseTestCase):
    def test_idle_session_is_logged_out(self):
        self.login(self.consultant)
        session = self.client.session
        session["last_activity"] = int(time.time()) - 31 * 60
        session.save()
        r = self.client.get(reverse("clients:list"))
        self.assertTrue(r["Location"].startswith(reverse("accounts:login")))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.SESSION_EXPIRED).exists())

    def test_security_headers(self):
        self.login(self.consultant)
        r = self.client.get(reverse("clients:list"))
        csp = r["Content-Security-Policy"]
        self.assertIn("script-src 'self';", csp)
        self.assertNotIn("'unsafe-inline'", csp.split("script-src")[1].split(";")[0])
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertIn("no-store", r["Cache-Control"])
        self.assertIn("camera=()", r["Permissions-Policy"])

    def test_no_inline_scripts_in_pages(self):
        self.login(self.admin)
        for name in ("clients:create", "clients:list", "billing:invoice_create"):
            body = self.client.get(reverse(name)).content.decode()
            self.assertNotIn("<script>", body, name)
            self.assertNotIn("onclick=", body, name)
            self.assertNotIn("onchange=", body, name)

    def test_healthcheck_needs_no_login(self):
        r = HttpClient().get("/healthz/")
        self.assertEqual(r.json(), {"status": "ok"})

    def test_logout_requires_post(self):
        self.login(self.consultant)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)


class AuditTrailTests(BaseTestCase):
    def test_entries_are_append_only(self):
        entry = AuditLog.objects.create(action=AuditLog.Action.LOGIN, resource_type="Test", description="x")
        entry.description = "changed"
        with self.assertRaises(PermissionError):
            entry.save()
        with self.assertRaises(PermissionError):
            entry.delete()
        with self.assertRaises(PermissionError):
            AuditLog.objects.all().delete()
        with self.assertRaises(PermissionError):
            AuditLog.objects.update(description="y")

    def test_hash_chain_verifies_and_detects_tampering(self):
        self.login(self.admin)
        self.client.get(reverse("reports:export_clients_csv"))
        call_command("verify_audit_log", verbosity=0)
        target = AuditLog.objects.order_by("id").first()
        with connection.cursor() as cur:
            cur.execute("UPDATE accounts_auditlog SET description = %s WHERE id = %s", ["edited by hand", target.pk])
        with self.assertRaises(CommandError):
            call_command("verify_audit_log", verbosity=0)

    def test_users_cannot_be_deleted_while_they_have_history(self):
        from django.db.models import ProtectedError

        AuditLog.objects.create(user=self.consultant, action=AuditLog.Action.LOGIN, resource_type="Auth", description="x")
        with self.assertRaises(ProtectedError):
            self.consultant.delete()

    def test_correct_action_codes(self):
        self.login(self.consultant)
        self.client.post(reverse("accounts:profile"), {"first_name": "C", "last_name": "D", "email": "consultant@example.com",
                                                       "phone_number": "", "fta_agent_number": "", "designation": "x",
                                                       "department": "VAT Compliance", "bio": ""})
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.PROFILE_UPDATED, user=self.consultant).exists())
        self.assertFalse(AuditLog.objects.filter(action=AuditLog.Action.CLIENT_UPDATED, resource_type="UserProfile").exists())

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_client_ip_read_behind_one_proxy(self):
        self.login(self.admin)
        self.client.get(reverse("reports:export_clients_csv"), HTTP_X_FORWARDED_FOR="203.0.113.9", REMOTE_ADDR="10.0.0.1")
        entry = AuditLog.objects.filter(action=AuditLog.Action.DATA_EXPORTED).first()
        self.assertEqual(entry.ip_address, "203.0.113.9")

    def test_superuser_is_always_admin_role(self):
        u = User.objects.create_superuser("root2", "r@example.com", PASSWORD)
        self.assertEqual(u.role, User.Role.ADMIN)
