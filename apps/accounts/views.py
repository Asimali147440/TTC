import base64
from io import BytesIO

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import (
    LoginView, LogoutView, PasswordChangeView, PasswordResetCompleteView, PasswordResetConfirmView,
    PasswordResetDoneView, PasswordResetView,
)
from django.core.cache import cache
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import CreateView, ListView, TemplateView, UpdateView
from django_otp import devices_for_user, match_token
from django_otp import login as otp_login
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.core.audit import log_event
from apps.core.permissions import CapabilityRequiredMixin, requires_two_factor

from apps.core.utils import absolute_url, get_client_ip

from .forms import (
    ConfirmPasswordForm, OTPTokenForm, StaffInviteForm, StaffUserUpdateForm, StyledSetPasswordForm,
    ThrottledPasswordResetForm, UserLoginForm, UserProfileUpdateForm, UserUpdateForm,
)
from .models import AuditLog, User, UserProfile

BACKUP_CODE_COUNT = 10
MAX_OTP_FAILURES = 5


def safe_next(request, default="reports:dashboard"):
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                  require_https=request.is_secure()):
        return target
    return reverse(default)


# ---------------------------------------------------------------------------
# Login / logout / password
# ---------------------------------------------------------------------------
class UserLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = UserLoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.request.user
        self.request.session["last_activity"] = None
        self.request.session["otp_failures"] = 0
        log_event(self.request, AuditLog.Action.LOGIN, "Authentication", user.pk,
                  f"{user.username} entered a correct password.", user=user)
        return response


class UserLogoutView(LogoutView):
    next_page = reverse_lazy("accounts:login")

    def post(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            log_event(request, AuditLog.Action.LOGOUT, "Authentication", request.user.pk,
                      f"{request.user.username} logged out.")
            messages.info(request, "You have been logged out.")
        return super().post(request, *args, **kwargs)


class UserPasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:profile")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for field in form.fields.values():
            field.widget.attrs.update({"class": "form-control"})
        return form

    def form_valid(self, form):
        response = super().form_valid(form)
        log_event(self.request, AuditLog.Action.PASSWORD_CHANGED, "User", self.request.user.pk,
                  f"{self.request.user.username} changed their password.")
        messages.success(self.request, "Your password has been changed.")
        return response


# ---------------------------------------------------------------------------
# Two-factor authentication
# ---------------------------------------------------------------------------
def _qr_data_uri(text):
    image = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buffer = BytesIO()
    image.save(buffer)
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _issue_backup_codes(user):
    device, _ = StaticDevice.objects.get_or_create(user=user, name="Backup codes")
    device.confirmed = True
    device.save()
    device.token_set.all().delete()
    codes = [StaticToken.random_token() for _ in range(BACKUP_CODE_COUNT)]
    StaticToken.objects.bulk_create([StaticToken(device=device, token=code) for code in codes])
    return codes


class TwoFactorSetupView(LoginRequiredMixin, View):
    template_name = "accounts/two_factor_setup.html"

    def _device(self, user):
        device = TOTPDevice.objects.filter(user=user, confirmed=False).first()
        if device is None:
            device = TOTPDevice.objects.create(user=user, name="Authenticator app", confirmed=False)
        return device

    def _context(self, device, form):
        return {
            "form": form,
            "qr_code": _qr_data_uri(device.config_url),
            "secret": base64.b32encode(device.bin_key).decode("ascii"),
            "required": requires_two_factor(self.request.user),
            "next": safe_next(self.request),
        }

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and TOTPDevice.objects.filter(user=request.user, confirmed=True).exists():
            messages.info(request, "Two-factor authentication is already set up. An administrator can reset it.")
            return redirect("accounts:profile")
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        return render(request, self.template_name, self._context(self._device(request.user), OTPTokenForm()))

    def post(self, request):
        device = self._device(request.user)
        form = OTPTokenForm(request.POST)
        if form.is_valid() and device.verify_token(form.cleaned_data["otp_token"]):
            with transaction.atomic():
                device.confirmed = True
                device.save()
                TOTPDevice.objects.filter(user=request.user, confirmed=False).delete()
                codes = _issue_backup_codes(request.user)
            otp_login(request, device)
            log_event(request, AuditLog.Action.TWO_FACTOR_ENABLED, "User", request.user.pk,
                      "Authenticator app confirmed; 10 backup codes issued.")
            return render(request, "accounts/two_factor_backup_codes.html",
                          {"codes": codes, "next": safe_next(request), "first_setup": True})
        form.add_error("otp_token", "That code is not correct. Check the time on your phone and try the newest code.")
        return render(request, self.template_name, self._context(device, form))


class TwoFactorVerifyView(LoginRequiredMixin, View):
    template_name = "accounts/two_factor_verify.html"

    def get(self, request):
        if request.user.is_verified():
            return redirect(safe_next(request))
        return render(request, self.template_name, {"form": OTPTokenForm(), "next": safe_next(request)})

    def post(self, request):
        form = OTPTokenForm(request.POST)
        device = match_token(request.user, form.cleaned_data["otp_token"]) if form.is_valid() else None
        if device is not None:
            otp_login(request, device)
            request.session["otp_failures"] = 0
            used_backup = isinstance(device, StaticDevice)
            log_event(request, AuditLog.Action.LOGIN, "Authentication", request.user.pk,
                      "Two-factor code accepted" + (" (backup code used)." if used_backup else "."))
            if used_backup:
                remaining = device.token_set.count()
                messages.warning(request, f"You used a backup code. {remaining} backup codes remain.")
            return redirect(safe_next(request))

        failures = request.session.get("otp_failures", 0) + 1
        request.session["otp_failures"] = failures
        log_event(request, AuditLog.Action.TWO_FACTOR_FAILED, "Authentication", request.user.pk,
                  f"Wrong two-factor code (attempt {failures} of {MAX_OTP_FAILURES}).")
        if failures >= MAX_OTP_FAILURES:
            logout(request)
            messages.error(request, "Too many wrong codes. You have been logged out; sign in again.")
            return redirect("accounts:login")
        form.add_error(None, "That code is not correct.")
        return render(request, self.template_name, {"form": form, "next": safe_next(request)})


class BackupCodesView(LoginRequiredMixin, View):
    """Regenerate backup codes (password required)."""

    template_name = "accounts/two_factor_backup_codes.html"

    def get(self, request):
        remaining = StaticToken.objects.filter(device__user=request.user, device__confirmed=True).count()
        return render(request, self.template_name, {"form": ConfirmPasswordForm(user=request.user), "remaining": remaining})

    def post(self, request):
        form = ConfirmPasswordForm(request.POST, user=request.user)
        if not request.user.has_two_factor:
            return redirect("accounts:two_factor_setup")
        if form.is_valid():
            codes = _issue_backup_codes(request.user)
            log_event(request, AuditLog.Action.BACKUP_CODES_REGENERATED, "User", request.user.pk,
                      "Backup codes regenerated; old codes no longer work.")
            return render(request, self.template_name, {"codes": codes})
        return render(request, self.template_name, {"form": form})


# ---------------------------------------------------------------------------
# Own profile
# ---------------------------------------------------------------------------
class UserProfileView(LoginRequiredMixin, TemplateView):
    template_name = "accounts/profile.html"

    def _context(self, user_form, profile_form):
        user = self.request.user
        token = getattr(getattr(user, "profile", None), "calendar_token", None)
        calendar_url = absolute_url(reverse("compliance:calendar_feed", args=[token]), self.request) if token else ""
        return {
            "calendar_url": calendar_url,
            "webcal_url": calendar_url.replace("https://", "webcal://").replace("http://", "webcal://") if calendar_url else "",
            "user_form": user_form,
            "profile_form": profile_form,
            "recent_logs": AuditLog.objects.filter(user=user)[:10],
            "two_factor_enabled": user.has_two_factor,
            "two_factor_required": requires_two_factor(user),
            "backup_codes_left": StaticToken.objects.filter(device__user=user, device__confirmed=True).count(),
        }

    def get(self, request, *args, **kwargs):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        return render(request, self.template_name,
                      self._context(UserUpdateForm(instance=request.user), UserProfileUpdateForm(instance=profile)))

    def post(self, request, *args, **kwargs):
        profile, _ = UserProfile.objects.get_or_create(user=request.user)
        user_form = UserUpdateForm(request.POST, instance=request.user)
        profile_form = UserProfileUpdateForm(request.POST, instance=profile)
        if user_form.is_valid() and profile_form.is_valid():
            changed = sorted(set(user_form.changed_data) | set(profile_form.changed_data))
            user_form.save()
            profile_form.save()
            log_event(request, AuditLog.Action.PROFILE_UPDATED, "UserProfile", request.user.pk,
                      f"Updated own profile fields: {', '.join(changed) or 'none'}.")
            messages.success(request, "Your profile has been updated.")
            return redirect("accounts:profile")
        return render(request, self.template_name, self._context(user_form, profile_form))


# ---------------------------------------------------------------------------
# Staff administration (Admin only)
# ---------------------------------------------------------------------------
class UserListView(CapabilityRequiredMixin, ListView):
    required_capability = "manage_users"
    model = User
    template_name = "accounts/user_list.html"
    context_object_name = "users_list"
    paginate_by = 25

    def get_queryset(self):
        return User.objects.select_related("profile").order_by("-is_active", "role", "username")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ids = [u.pk for u in context["users_list"]]
        context["two_factor_ids"] = set(
            TOTPDevice.objects.filter(user_id__in=ids, confirmed=True).values_list("user_id", flat=True)
        )
        from apps.core.transfer import site_is_empty

        context["show_import"] = site_is_empty()
        return context


def set_password_link(user, request=None):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return absolute_url(reverse("accounts:password_reset_confirm", args=[uid, token]), request)


def send_invitation(request, user):
    """Email a set-password link. Returns the link when email is not configured, so an admin can pass it on."""
    link = set_password_link(user, request)
    body = render_to_string("emails/invitation.txt", {
        "user": user, "link": link, "firm": settings.FIRM_NAME or "Trackwise",
        "login_url": absolute_url(reverse("accounts:login"), request), "invited_by": request.user,
    })
    log_event(request, AuditLog.Action.INVITATION_SENT, "User", user.pk,
              f"Invitation for {user.username} " + ("emailed to " + user.email if settings.EMAIL_CONFIGURED
                                                    else "link shown to the administrator (email not configured)."))
    if settings.EMAIL_CONFIGURED:
        send_mail(f"{settings.EMAIL_SUBJECT_PREFIX}Your account is ready", body, None, [user.email])
        return None
    return link


class UserCreateView(CapabilityRequiredMixin, CreateView):
    required_capability = "manage_users"
    model = User
    form_class = StaffInviteForm
    template_name = "accounts/user_form.html"

    def form_valid(self, form):
        user = form.save(commit=False)
        user.set_unusable_password()
        user.save()
        self.object = user
        log_event(self.request, AuditLog.Action.USER_CREATED, "User", user.pk,
                  f"Created staff account {user.username} with role {user.role}.")
        link = send_invitation(self.request, user)
        if link:
            return render(self.request, "accounts/invite_link.html", {"invitee": user, "link": link})
        messages.success(self.request, f"Invitation emailed to {user.email}.")
        return redirect("accounts:user_list")


class UserResendInviteView(CapabilityRequiredMixin, View):
    """Send a fresh set-password link (also the way to help someone locked out of their password)."""

    required_capability = "manage_users"

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk, is_active=True)
        link = send_invitation(request, user)
        if link:
            return render(request, "accounts/invite_link.html", {"invitee": user, "link": link})
        messages.success(request, f"A new set-password link was emailed to {user.email}.")
        return redirect("accounts:user_edit", pk=user.pk)


class StaffPasswordResetView(PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    form_class = ThrottledPasswordResetForm
    email_template_name = "emails/password_reset.txt"
    subject_template_name = "emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")

    def form_valid(self, form):
        key = f"pwreset:{get_client_ip(self.request)}"
        count = cache.get_or_set(key, 0, 3600)
        if count >= settings.PASSWORD_RESET_REQUESTS_PER_HOUR:
            return redirect(self.success_url)  # same answer either way, nothing sent
        cache.incr(key)
        log_event(self.request, AuditLog.Action.PASSWORD_RESET_REQUESTED, "Authentication", "",
                  f"Password reset requested for '{form.cleaned_data['email'][:100]}'.")
        if settings.SITE_URL:
            from urllib.parse import urlparse

            parsed = urlparse(settings.SITE_URL)
            self.extra_email_context = {"site_root": settings.SITE_URL}
            self.domain_override = parsed.netloc
        return super().form_valid(form)


class StaffPasswordResetDoneView(PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class StaffPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    form_class = StyledSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        log_event(self.request, AuditLog.Action.PASSWORD_CHANGED, "User", form.user.pk,
                  f"{form.user.username} set a new password from an emailed link.", user=form.user)
        return response


class StaffPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


class UserUpdateView(CapabilityRequiredMixin, UpdateView):
    required_capability = "manage_users"
    model = User
    form_class = StaffUserUpdateForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:user_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["editor"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["target_has_two_factor"] = self.object.has_two_factor
        return context

    def form_valid(self, form):
        changes = []
        for name in form.changed_data:
            before = form.initial.get(name)
            after = form.cleaned_data.get(name)
            changes.append(f"{name}: {before!r} -> {after!r}")
        response = super().form_valid(form)
        log_event(self.request, AuditLog.Action.USER_UPDATED, "User", self.object.pk,
                  f"Updated {self.object.username}. " + ("; ".join(changes) or "No changes."))
        messages.success(self.request, f"Account '{self.object.username}' updated.")
        return response


class UserResetTwoFactorView(CapabilityRequiredMixin, View):
    required_capability = "manage_users"

    def post(self, request, pk):
        target = get_object_or_404(User, pk=pk)
        removed = 0
        for device in list(devices_for_user(target, confirmed=None)):
            device.delete()
            removed += 1
        log_event(request, AuditLog.Action.TWO_FACTOR_RESET, "User", target.pk,
                  f"Two-factor authentication reset for {target.username} ({removed} devices removed).")
        messages.success(request, f"Two-factor authentication reset for {target.username}. "
                                  "They will set it up again at their next login.")
        return redirect("accounts:user_edit", pk=target.pk)


class AuditLogListView(CapabilityRequiredMixin, ListView):
    required_capability = "view_audit_log"
    model = AuditLog
    template_name = "accounts/audit_log.html"
    context_object_name = "logs"
    paginate_by = 50

    def get_queryset(self):
        qs = AuditLog.objects.select_related("user")
        params = self.request.GET
        if params.get("action"):
            qs = qs.filter(action=params["action"])
        if params.get("user"):
            qs = qs.filter(username__icontains=params["user"].strip())
        if params.get("q"):
            qs = qs.filter(description__icontains=params["q"].strip())
        date_from = parse_date(params.get("from", "") or "")
        date_to = parse_date(params.get("to", "") or "")
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)
        if params.get("security") == "1":
            qs = qs.filter(action__in=AuditLog.SECURITY_ACTIONS)
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["actions"] = AuditLog.Action.choices
        context["security_actions"] = AuditLog.SECURITY_ACTIONS
        context["filters"] = self.request.GET
        query = self.request.GET.copy()
        query.pop("page", None)
        context["filter_query"] = query.urlencode()
        return context
