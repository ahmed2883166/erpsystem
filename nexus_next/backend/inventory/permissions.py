from rest_framework.permissions import SAFE_METHODS

from accounting.permissions import CompanyRolePermission, is_company_module_action_denied
from companies.access import has_company_role, is_platform_owner


class InventoryAccessPermission(CompanyRolePermission):
    """أمين المخزن ينشئ ويعدل مسودات الحركات فقط، ولا يرحّل أو يطّلع على التقييم."""

    message = "ليس لديك الصلاحية المطلوبة لتنفيذ هذه العملية."

    restricted_read_viewsets = {
        "InventoryCountViewSet",
        "InventoryCountLineViewSet",
        "InventoryValuationAssessmentViewSet",
    }
    restricted_read_actions = {"stock_aging", "valuation_integrity", "cost_aging", "reconciliation"}

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False

        view_name = view.__class__.__name__
        action = getattr(view, "action", None)

        # Warehouse clerks may read ordinary inventory operational screens;
        # queryset branch scoping remains responsible for limiting the data.
        if (
            request.method in SAFE_METHODS
            and view.__class__.__module__.startswith("inventory.")
            and has_company_role_anywhere(request.user, ("warehouse_clerk",))
        ):
            if view_name in self.restricted_read_viewsets or action in self.restricted_read_actions:
                return False
            company_id = _requested_company_id(request)
            return not is_company_module_action_denied(request.user, request, view, company_id)

        # Draft stock movements are a narrowly scoped warehouse-clerk action.
        # Resolve this explicit role path before applying the generic module
        # guard, while still honoring per-membership module denials.
        if view_name == "StockMovementViewSet" and action == "create":
            company_id = request.data.get("company")
            if company_id in (None, ""):
                return True
            try:
                company_id = int(company_id)
            except (TypeError, ValueError):
                return False
            allowed = has_company_role(
                request.user, company_id, ("admin", "accountant", "warehouse_manager", "warehouse_clerk")
            )
            return allowed and not is_company_module_action_denied(request.user, request, view, company_id)

        if is_company_module_action_denied(request.user, request, view):
            return False

        if request.method in SAFE_METHODS:
            if view_name in self.restricted_read_viewsets or action in self.restricted_read_actions:
                company_id = _requested_company_id(request)
                restricted_roles = ("warehouse_clerk", "sales_manager", "sales_officer")
                # A global superuser may inspect operational reports; ordinary
                # warehouse clerks and sales roles remain restricted.
                if not request.user.is_superuser or is_platform_owner(request.user):
                    if company_id and has_company_role(request.user, company_id, restricted_roles):
                        return False
                    if not company_id and has_company_role_anywhere(request.user, restricted_roles):
                        return False
            return super().has_permission(request, view)

        return super().has_permission(request, view)

    def has_object_permission(self, request, view, obj):
        if (
            request.method not in SAFE_METHODS
            and view.__class__.__name__ == "StockMovementViewSet"
            and getattr(view, "action", None) in ("update", "partial_update")
            and getattr(obj, "status", None) == "draft"
        ):
            return has_company_role(
                request.user, obj.company_id, ("admin", "accountant", "warehouse_manager", "warehouse_clerk")
            )
        return super().has_object_permission(request, view, obj)


def _requested_company_id(request):
    raw = request.query_params.get("company") or request.data.get("company")
    try:
        return int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


def has_company_role_anywhere(user, roles):
    from companies.models import CompanyMembership
    return CompanyMembership.objects.filter(
        user=user, is_active=True, company__is_active=True, role__in=roles
    ).exists()
