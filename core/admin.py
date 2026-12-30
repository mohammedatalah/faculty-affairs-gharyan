from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import models as m


class ManagerAccess:
    """Office manager and technical admin may edit reference tables."""

    def has_module_permission(self, request):
        return request.user.is_active and (request.user.is_superuser or request.user.role in ("manager", "tech"))

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    has_change_permission = has_add_permission = has_view_permission

    def has_delete_permission(self, request, obj=None):
        # Deleting is reserved to the administrative PC.
        from .sync import is_admin_pc
        return request.user.is_superuser and is_admin_pc()


@admin.register(m.User)
class UserAdminX(ManagerAccess, UserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "department", "is_active", "last_login")
    list_filter = ("role", "is_active")
    fieldsets = ((None, {"fields": ("username", "password")}),
                 ("البيانات", {"fields": ("first_name", "last_name", "role", "department", "is_active")}))
    add_fieldsets = ((None, {"fields": ("username", "first_name", "last_name", "role", "department",
                                        "password1", "password2")}),)

    def save_model(self, request, obj, form, change):
        obj.is_staff = obj.role in ("manager", "tech")
        super().save_model(request, obj, form, change)


@admin.register(m.Department)
class DepartmentAdmin(ManagerAccess, admin.ModelAdmin):
    list_display = ("name", "code", "is_active")


@admin.register(m.AcademicRank)
class RankAdmin(ManagerAccess, admin.ModelAdmin):
    list_display = ("name", "job_grade", "sort_order")


@admin.register(m.PromotionRule)
class RuleAdmin(ManagerAccess, admin.ModelAdmin):
    list_display = ("from_rank", "to_rank", "qualification", "min_years", "min_research", "last_reviewed_at")


@admin.register(m.DocumentType)
class DocTypeAdmin(ManagerAccess, admin.ModelAdmin):
    list_display = ("name", "category", "scope", "is_required", "is_active", "applies_to", "condition",
                    "sort_order")
    list_filter = ("scope", "is_required", "is_active", "category")
    list_editable = ("is_required", "is_active", "sort_order")


@admin.register(m.AlertRule)
class AlertRuleAdmin(ManagerAccess, admin.ModelAdmin):
    list_display = ("rule_type", "days_before", "is_active", "last_reviewed_at")


@admin.register(m.AuditLog)
class AuditAdmin(admin.ModelAdmin):
    list_display = ("at", "username", "operation", "table_name", "record_label")
    list_filter = ("operation", "table_name")
    search_fields = ("username", "record_label")

    def has_module_permission(self, request):
        return request.user.is_superuser or request.user.role == "manager"

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# Arabic empty choice in the admin "action" list (Django's default is English).
_orig_action_choices = admin.ModelAdmin.get_action_choices


def _action_choices(self, request, default_choices=None):
    return _orig_action_choices(self, request, default_choices=[("", "— اختر إجراءً —")])


admin.ModelAdmin.get_action_choices = _action_choices

