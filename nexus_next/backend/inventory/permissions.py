from rest_framework.permissions import BasePermission, SAFE_METHODS

from companies.access import has_company_role


class InventoryAccessPermission(BasePermission):
    """أمين المخزن ينشئ ويعدل مسودات الحركات فقط، ولا يرحّل أو يطّلع على التقييم."""

    message = "ليس لديك الصلاحية المطلوبة لتنفيذ هذه العملية."

    restricted_read_viewsets = {
        "StockBalanceViewSet",
        "InventoryCountViewSet",
        "InventoryCountLineViewSet",
        "InventoryValuationAssessmentViewSet",
    }

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False

        view_name = view.__class__.__name__
        action = getattr(view, "action", None)

        if request.method in SAFE_METHODS:
            if view_name in self.restricted_read_viewsets or action == "stock_card":
                company_id = _requested_company_id(request)
                if company_id and has_company_role(user, company_id, ("warehouse_clerk",)):
                    return False
                if not company_id and has_company_role_anywhere(user, ("warehouse_clerk",)):
                    return False
            return True

        if view_name == "StockMovementViewSet" and action == "create":
            company_id = request.data.get("company")
            if company_id in (None, ""):
                return True
            try:
                company_id = int(company_id)
            except (TypeError, ValueError):
                return False
            return has_company_role(user, company_id, ("admin", "accountant", "warehouse_clerk"))

        return True

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True

        company_id = getattr(obj, "company_id", None)
        if company_id is None and hasattr(obj, "count"):
            company_id = obj.count.company_id
        if company_id is None:
            return False

        if view.__class__.__name__ == "StockMovementViewSet":
            action = getattr(view, "action", None)
            if action in ("update", "partial_update") and getattr(obj, "status", None) == "draft":
                return has_company_role(
                    request.user, company_id, ("admin", "accountant", "warehouse_clerk")
                )
            return has_company_role(request.user, company_id, ("admin", "accountant"))

        return has_company_role(request.user, company_id, ("admin", "accountant"))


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
