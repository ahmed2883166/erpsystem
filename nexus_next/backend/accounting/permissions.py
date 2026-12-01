from rest_framework.permissions import BasePermission, SAFE_METHODS

from companies.access import has_company_role


HR_ONLY_ROLES = (
    "hr_manager",
    "hr_officer",
    "payroll_officer",
    "attendance_officer",
    "hr_auditor",
    "employee",
)


def _requested_company_id(request):
    raw = request.query_params.get("company") or request.data.get("company")
    try:
        return int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _has_hr_only_role(user, company_id=None):
    from companies.models import CompanyMembership

    memberships = CompanyMembership.objects.filter(
        user=user,
        is_active=True,
        company__is_active=True,
        role__in=HR_ONLY_ROLES,
    )
    if company_id is not None:
        memberships = memberships.filter(company_id=company_id)
    return memberships.exists()


def _is_hr_module(view):
    return view.__class__.__module__.startswith("hr.")


def _is_hr_only_for_request(user, request, view):
    if _is_hr_module(view):
        return False
    company_id = _requested_company_id(request)
    if company_id is not None:
        return _has_hr_only_role(user, company_id)
    # Unscoped list/create requests are ambiguous for users with multiple
    # company memberships. Require an explicit company rather than risking
    # exposure of another tenant's HR data.
    return not getattr(view, "detail", False) and _has_hr_only_role(user)


class WarehouseClerkExcludedPermission(BasePermission):
    """Exclude warehouse clerks and HR-only roles from unrelated application modules."""

    message = "هذا القسم غير متاح للدور الوظيفي الحالي."

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if _is_hr_only_for_request(request.user, request, view):
            return False
        from companies.models import CompanyMembership
        return not CompanyMembership.objects.filter(
            user=request.user,
            is_active=True,
            company__is_active=True,
            role=CompanyMembership.Role.WAREHOUSE_CLERK,
        ).exists()

    def has_object_permission(self, request, view, obj):
        if _is_hr_module(view):
            return True
        company_id = getattr(obj, "company_id", None)
        if company_id is not None and _has_hr_only_role(request.user, company_id):
            return False
        return True


class CompanyRolePermission(BasePermission):
    """Company membership roles control access and writes for company modules."""

    message = "ليس لديك الدور أو الصلاحية المطلوبة لتنفيذ هذا الإجراء."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if _is_hr_only_for_request(request.user, request, view):
            return False
        # Internal auditors are strictly read-only, including create endpoints
        # where DRF does not invoke object-level permissions.
        from companies.models import CompanyMembership
        company_id = _requested_company_id(request)
        if company_id is None:
            object_id = getattr(view, "kwargs", {}).get("pk")
            queryset = getattr(view, "queryset", None)
            if object_id is not None and queryset is not None:
                target = queryset.filter(pk=object_id).only("id").first()
                company_id = getattr(target, "company_id", None)
        if (
            request.method not in SAFE_METHODS
            and company_id is not None
            and CompanyMembership.objects.filter(
                user=request.user,
                company_id=company_id,
                is_active=True,
                company__is_active=True,
                role=CompanyMembership.Role.INTERNAL_AUDITOR,
            ).exists()
        ):
            return False
        # Operational roles are restricted server-side, not only by hidden navigation.
        from companies.models import CompanyMembership
        operational_roles = (
            CompanyMembership.Role.PURCHASING_MANAGER, CompanyMembership.Role.PURCHASING_OFFICER,
            CompanyMembership.Role.SALES_MANAGER, CompanyMembership.Role.SALES_OFFICER,
            CompanyMembership.Role.WAREHOUSE_MANAGER, CompanyMembership.Role.WAREHOUSE_CLERK,
        )
        operational_memberships = CompanyMembership.objects.filter(
            user=request.user, is_active=True, company__is_active=True, role__in=operational_roles,
        )
        if operational_memberships.exists():
            if company_id is None:
                return False
            company_roles = set(CompanyMembership.objects.filter(
                user=request.user, company_id=company_id, is_active=True, company__is_active=True,
            ).values_list("role", flat=True))
            operational_company_roles = company_roles.intersection({
                "purchasing_manager", "purchasing_officer", "sales_manager", "sales_officer",
                "warehouse_manager", "warehouse_clerk",
            })
            if operational_company_roles:
                module = view.__class__.__module__
                is_inventory = module.startswith("inventory.")
                is_purchasing = module.startswith("purchasing.")
                is_sales = module.startswith("sales.")
                is_suppliers = module.startswith("suppliers.")
                is_customers = module.startswith("customers.")
                allowed = False
                if (is_purchasing or is_suppliers) and operational_company_roles.intersection({"purchasing_manager", "purchasing_officer"}):
                    allowed = True
                if (is_sales or is_customers) and operational_company_roles.intersection({"sales_manager", "sales_officer"}):
                    allowed = True
                if is_inventory and request.method in SAFE_METHODS:
                    allowed = bool(operational_company_roles.intersection({
                        "purchasing_manager", "purchasing_officer", "sales_manager", "sales_officer",
                        "warehouse_manager", "warehouse_clerk",
                    }))
                elif is_inventory:
                    allowed = bool(operational_company_roles.intersection({"warehouse_manager", "warehouse_clerk"}))
                if not allowed:
                    return False
        # Warehouse clerks are restricted to inventory endpoints, including read-only APIs.
        from companies.models import CompanyMembership
        warehouse_clerk_memberships = CompanyMembership.objects.filter(
            user=request.user,
            is_active=True,
            company__is_active=True,
            role=CompanyMembership.Role.WAREHOUSE_CLERK,
        )
        if company_id is not None:
            warehouse_clerk_memberships = warehouse_clerk_memberships.filter(company_id=company_id)
        if warehouse_clerk_memberships.exists() and not view.__class__.__module__.startswith("inventory."):
            return False
        return True

    def has_object_permission(self, request, view, obj):
        company_id = getattr(obj, "company_id", None)
        if not _is_hr_module(view) and company_id is not None and _has_hr_only_role(request.user, company_id):
            return False
        if request.method in SAFE_METHODS:
            return True
        if has_company_role(request.user, obj.company_id, ("internal_auditor",)):
            return False
        roles = getattr(view, "admin_roles", ("admin",)) if view.action == "destroy" else getattr(view, "write_roles", ("admin", "accountant"))
        return has_company_role(request.user, obj.company_id, roles)
