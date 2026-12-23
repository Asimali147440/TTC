from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.UserLoginView.as_view(), name="login"),
    path("logout/", views.UserLogoutView.as_view(), name="logout"),
    path("password/", views.UserPasswordChangeView.as_view(), name="password_change"),
    path("password-reset/", views.StaffPasswordResetView.as_view(), name="password_reset"),
    path("password-reset/sent/", views.StaffPasswordResetDoneView.as_view(), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", views.StaffPasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("reset/done/", views.StaffPasswordResetCompleteView.as_view(), name="password_reset_complete"),
    path("two-factor/setup/", views.TwoFactorSetupView.as_view(), name="two_factor_setup"),
    path("two-factor/verify/", views.TwoFactorVerifyView.as_view(), name="two_factor_verify"),
    path("two-factor/backup-codes/", views.BackupCodesView.as_view(), name="two_factor_backup_codes"),
    path("profile/", views.UserProfileView.as_view(), name="profile"),
    path("users/", views.UserListView.as_view(), name="user_list"),
    path("users/add/", views.UserCreateView.as_view(), name="user_create"),
    path("users/<int:pk>/edit/", views.UserUpdateView.as_view(), name="user_edit"),
    path("users/<int:pk>/reset-2fa/", views.UserResetTwoFactorView.as_view(), name="user_reset_2fa"),
    path("users/<int:pk>/invite/", views.UserResendInviteView.as_view(), name="user_resend_invite"),
    path("audit-logs/", views.AuditLogListView.as_view(), name="audit_logs"),
]
