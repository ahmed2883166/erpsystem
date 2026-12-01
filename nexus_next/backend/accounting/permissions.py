from rest_framework.permissions import BasePermission, SAFE_METHODS

from companies.access import has_company_role


class WarehouseClerkExcludedPermission(BasePermission):
    """Allow authenticated users except warehouse clerks outside inventory APIs."""

    message = "هذا القسم غير متاح لدور أمين المخزن."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if view.__class__.__module__.startswith("inventory."):
            return True
        from companies.models import CompanyMembership
        return not CompanyMembership.objects.filter(
            user=request.user,
            is_active=True,
            company__is_active=True,
            role=CompanyMembership.Role.WAREHOUSE_CLERK,
        ).exists()

    def has_object_permission(self, request, view, obj):
        return True


class CompanyRolePermission(BasePermission):
    """Company membership roles control accounting writes; queryset scoping controls reads."""

    message = "ليس لديك الدور أو الصلاحية المطلوبة لتنفيذ هذا الإجراء."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if not view.__class__.__module__.startswith("inventory."):
            # Warehouse clerks are restricted to inventory endpoints, including read-only APIs.
            from companies.models import CompanyMembership
            if CompanyMembership.objects.filter(
                user=request.user,
                is_active=True,
                company__is_active=True,
                role=CompanyMembership.Role.WAREHOUSE_CLERK,
            ).exists():
                return False
        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        roles = getattr(view, "admin_roles", ("admin",)) if view.action == "destroy" else getattr(view, "write_roles", ("admin", "accountant"))
        return has_company_role(request.user, obj.company_id, roles)
