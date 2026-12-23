from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import AuditLog, User, UserProfile


class UserProfileInline(admin.StackedInline):
    model = UserProfile
    can_delete = False
    verbose_name_plural = "Profile Details"


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    inlines = (UserProfileInline,)
    list_display = ("username", "email", "first_name", "last_name", "role", "employee_id", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff", "is_superuser")
    search_fields = ("username", "first_name", "last_name", "email", "employee_id", "fta_agent_number")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("UAE Tax Practice Details", {"fields": ("role", "employee_id", "phone_number", "fta_agent_number", "is_active_consultant")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("UAE Tax Practice Details", {"fields": ("role", "employee_id", "phone_number", "fta_agent_number", "is_active_consultant")}),
    )

    def has_delete_permission(self, request, obj=None):
        # Deactivate accounts instead, so the audit trail keeps its owner.
        return False


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "username", "action", "resource_type", "resource_id", "ip_address")
    list_filter = ("action", "resource_type", "created_at")
    search_fields = ("description", "resource_id", "username")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
