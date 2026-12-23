from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, SetPasswordForm, UserCreationForm

from .models import User, UserProfile


def resolve_login_name(value):
    """Accept a username or an email address; return the username to authenticate."""
    value = (value or "").strip()
    if "@" in value:
        match = User.objects.filter(email__iexact=value).only("username").first()
        if match:
            return match.username
    return value


def axes_username(request, credentials=None):
    """Username used by django-axes to count failures (email logins count against the same user)."""
    raw = (credentials or {}).get("username") or request.POST.get("username", "")
    return resolve_login_name(raw)


class UserLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Username or email",
        max_length=254,
        widget=forms.TextInput(attrs={
            "class": "form-control form-control-lg",
            "placeholder": "Enter your username or email",
            "autocomplete": "username",
            "autofocus": True,
        }),
    )
    password = forms.CharField(
        strip=False,
        widget=forms.PasswordInput(attrs={
            "class": "form-control form-control-lg",
            "placeholder": "Enter your password",
            "autocomplete": "current-password",
        }),
    )

    error_messages = {
        "invalid_login": "Incorrect username/email or password.",
        "inactive": "This account is inactive. Contact your administrator.",
    }

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if username and password:
            self.user_cache = authenticate(self.request, username=resolve_login_name(username), password=password)
            if self.user_cache is None:
                raise self.get_invalid_login_error()
            self.confirm_login_allowed(self.user_cache)
        return self.cleaned_data


STAFF_WIDGETS = {
    "username": forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    "first_name": forms.TextInput(attrs={"class": "form-control"}),
    "last_name": forms.TextInput(attrs={"class": "form-control"}),
    "email": forms.EmailInput(attrs={"class": "form-control"}),
    "role": forms.Select(attrs={"class": "form-select"}),
    "employee_id": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. TTC-102"}),
    "phone_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "+971 50 123 4567"}),
    "fta_agent_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. TAN-20014"}),
    "is_active_consultant": forms.CheckboxInput(attrs={"class": "form-check-input"}),
    "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
}


class StaffInviteForm(forms.ModelForm):
    """Create a staff account without a password; the person chooses it from an invitation link."""

    first_name = forms.CharField(required=True, widget=STAFF_WIDGETS["first_name"])
    last_name = forms.CharField(required=True, widget=STAFF_WIDGETS["last_name"])
    email = forms.EmailField(required=True, widget=STAFF_WIDGETS["email"],
                             help_text="The invitation and password links are sent here.")

    class Meta:
        model = User
        fields = ("username", "email", "first_name", "last_name", "role", "employee_id",
                  "phone_number", "fta_agent_number", "is_active_consultant")
        widgets = STAFF_WIDGETS

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Another account already uses this email address.")
        return email


class ThrottledPasswordResetForm(PasswordResetForm):
    email = forms.EmailField(label="Your work email", max_length=254,
                             widget=forms.EmailInput(attrs={"class": "form-control form-control-lg", "autocomplete": "email"}))


class StyledSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control", "autocomplete": "new-password"})


class StaffUserCreationForm(UserCreationForm):
    first_name = forms.CharField(required=True, widget=STAFF_WIDGETS["first_name"])
    last_name = forms.CharField(required=True, widget=STAFF_WIDGETS["last_name"])
    email = forms.EmailField(required=True, widget=STAFF_WIDGETS["email"])

    class Meta(UserCreationForm.Meta):
        model = User
        fields = (
            "username", "email", "first_name", "last_name",
            "role", "employee_id", "phone_number", "fta_agent_number", "is_active_consultant",
        )
        widgets = STAFF_WIDGETS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("password1", "password2"):
            self.fields[name].widget.attrs.update({"class": "form-control", "autocomplete": "new-password"})

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Another account already uses this email address.")
        return email


class StaffUserUpdateForm(forms.ModelForm):
    """Used by administrators to edit another staff account."""

    class Meta:
        model = User
        fields = (
            "first_name", "last_name", "email", "role", "employee_id", "phone_number",
            "fta_agent_number", "is_active_consultant", "is_active",
        )
        widgets = STAFF_WIDGETS
        help_texts = {"is_active": "Untick to block this person from logging in. Accounts are deactivated, never deleted, so their audit history is kept."}

    def __init__(self, *args, editor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        if editor is not None and self.instance.pk == editor.pk:
            # Nobody can remove their own admin rights or lock themselves out.
            self.fields["role"].disabled = True
            self.fields["is_active"].disabled = True

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another account already uses this email address.")
        return email


class UserUpdateForm(forms.ModelForm):
    """A user editing their own details (no role or status changes)."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone_number", "fta_agent_number")
        widgets = STAFF_WIDGETS

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another account already uses this email address.")
        return email


class UserProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = ("designation", "department", "bio", "email_reminders")
        widgets = {
            "email_reminders": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "designation": forms.TextInput(attrs={"class": "form-control"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "bio": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }


class OTPTokenForm(forms.Form):
    otp_token = forms.CharField(
        label="Authentication code",
        max_length=16,
        widget=forms.TextInput(attrs={
            "class": "form-control form-control-lg text-center font-monospace",
            "autocomplete": "one-time-code",
            "inputmode": "numeric",
            "autofocus": True,
            "placeholder": "123456",
        }),
    )

    def clean_otp_token(self):
        return self.cleaned_data["otp_token"].replace(" ", "").strip()


class ConfirmPasswordForm(forms.Form):
    password = forms.CharField(
        label="Your password",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "current-password"}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not self.user.check_password(password):
            raise forms.ValidationError("Incorrect password.")
        return password
