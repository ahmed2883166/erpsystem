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
    """Read the requested tenant safely from either DRF or Django requests."""
    query_params = getattr(request, "query_params", None)
    if query_params is None:
        query_params = getattr(request, "GET", {})
    data = getattr(request, "data", None)
    if data is None:
        data = getattr(request, "POST", {})
    raw = query_params.get("company") or data.get("company")
    try:
        return int(raw) if raw not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _resolve_object_company_id(obj):
    """Resolve tenant ownership for both document headers and related detail rows."""
    company_id = getattr(obj, "company_id", None) or getattr(obj, "company_id_for_permission", None)
    if company_id is not None:
        return company_id
    for relation_path in (
        "order", "invoice", "movement", "transfer", "employee", "cycle",
        "receipt", "rfq", "quotation", "request", "candidate__request",
        "result__cycle", "warehouse",
    ):
        related = obj
        for part in relation_path.split("__"):
            related = getattr(related, part, None) if related is not None else None
        if related is None:
            continue
        company_id = getattr(related, "company_id", None) or getattr(related, "company_id_for_permission", None)
        if company_id is None:
            warehouse = getattr(related, "warehouse", None)
            company_id = getattr(warehouse, "company_id", None) if warehouse is not None else None
        if company_id is not None:
            return company_id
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
        if is_company_module_action_denied(request.user, request, view):
            return False
        if _is_hr_only_for_request(request.user, request, view):
            return False
        from companies.models import CompanyMembership
        memberships = CompanyMembership.objects.filter(
            user=request.user, is_active=True, company__is_active=True,
        )
        # Roles are scoped to a company. Resolve the target for both list and
        # detail requests before excluding warehouse clerks from other modules.
        company_id = _requested_company_id(request)
        if company_id is None:
            object_id = getattr(view, "kwargs", {}).get("pk")
            queryset = getattr(view, "queryset", None)
            if object_id is not None and queryset is not None:
                target = queryset.filter(pk=object_id).first()
                company_id = _resolve_object_company_id(target) if target is not None else None

        warehouse_clerks = memberships.filter(role=CompanyMembership.Role.WAREHOUSE_CLERK)
        if company_id is not None:
            warehouse_clerks = warehouse_clerks.filter(company_id=company_id)
        if warehouse_clerks.exists():
            return False

        if request.method not in SAFE_METHODS:
            auditors = memberships.filter(role=CompanyMembership.Role.INTERNAL_AUDITOR)
            if company_id is None and auditors.exists():
                return False
            if company_id is not None and auditors.filter(company_id=company_id).exists():
                return False
        return True

    def has_object_permission(self, request, view, obj):
        if _is_hr_module(view):
            company_id = _resolve_object_company_id(obj)
            return not is_company_module_action_denied(request.user, request, view, company_id)
        company_id = _resolve_object_company_id(obj)
        if company_id is not None and _has_hr_only_role(request.user, company_id):
            return False
        if request.method not in SAFE_METHODS:
            from companies.models import CompanyMembership
            auditors = CompanyMembership.objects.filter(
                user=request.user, is_active=True, company__is_active=True,
                role=CompanyMembership.Role.INTERNAL_AUDITOR,
            )
            if company_id is None and auditors.exists():
                return False
            if company_id is not None and auditors.filter(company_id=company_id).exists():
                return False
        return True


_MODULE_PREFIXES = (
    ("accounting.", "accounting"),
    ("sales.", "sales"),
    ("purchasing.", "purchasing"),
    ("inventory.", "inventory"),
    ("treasury.", "treasury"),
    ("assets.", "fixed_assets"),
    ("customers.", "customers"),
    ("suppliers.", "suppliers"),
    ("hr.", "hr"),
    ("approvals.", "approvals"),
    ("tax.", "tax"),
    ("taxes.", "tax"),
    ("companies.", "setup"),
)


_REPORT_SCREEN_PATHS = {
    "trial-balance": "trial-balance",
    "balance-sheet": "balance-sheet",
    "income-statement": "income-statement",
    "general-ledger": "general-ledger",
    "changes-in-equity": "equity-changes",
    "direct-cash-flow": "cash-flow-direct",
    "indirect-cash-flow": "cash-flow-indirect",
    "expense-analysis": "expense-analysis",
}


def _report_screen_key_from_request(request):
    """Resolve report permissions from the routed URL as well as the DRF action name."""
    path = getattr(request, "path_info", None) or getattr(request, "path", "")
    endpoint = path.rstrip("/").rsplit("/", 1)[-1]
    return _REPORT_SCREEN_PATHS.get(endpoint)


def _module_action_for_request(request, view):
    """Map a DRF endpoint to a conservative module/action permission key."""
    module_path = view.__class__.__module__
    module = next((key for prefix, key in _MODULE_PREFIXES if module_path.startswith(prefix)), None)
    if module is None:
        return None, None
    class_name = view.__class__.__name__
    routed_report_screen = _report_screen_key_from_request(request)
    report_actions = {
        "trial_balance", "balance_sheet", "income_statement", "general_ledger",
        "changes_in_equity", "direct_cash_flow", "indirect_cash_flow", "expense_analysis",
        "asset_supplier_balance", "asset_recoverable_input_vat", "vat_return",
    }
    if module == "accounting" and class_name == "TaxCodeViewSet":
        module = "tax"
    elif module == "accounting" and (
        "Report" in class_name
        or class_name == "SubledgerReconciliationView"
        or class_name.startswith(("TrialBalance", "IncomeStatement", "BalanceSheet", "CashFlow", "GeneralLedger", "EquityChanges"))
        or class_name == "AccountingViewSet" and getattr(view, "action", None) in report_actions
        or routed_report_screen is not None and module == "accounting"
    ):
        module = "reports"
    elif module == "setup" and class_name == "FiscalYearViewSet":
        module = "accounting"
    if request.method in SAFE_METHODS:
        return module, "view"
    action = getattr(view, "action", None)
    if action in {"export", "export_csv", "export_excel", "export_pdf", "download"}:
        return module, "export"
    if action in {"post", "reverse", "reopen", "close", "revalue", "depreciate", "dispose", "pay", "complete_payment"}:
        return module, "post"
    if action in {"approve", "reject", "review", "award", "accept", "decline", "confirm", "submit", "send_to_review"}:
        return module, "approve"
    if action == "create" or request.method == "POST" and action is None:
        return module, "create"
    if action in {"update", "partial_update"} or request.method in {"PUT", "PATCH"} and action is None:
        return module, "update"
    if action == "destroy" or request.method == "DELETE":
        return module, "delete"
    return module, "create"


def _screen_key_for_view(view, module, request=None):
    """Resolve the navigation screen controlled by an endpoint, when it is more specific than its module."""
    name = view.__class__.__name__
    if module == "tax":
        return "tax"
    if module == "accounting":
        if "Accrual" in name:
            return "accruals"
        if name == "AccountingViewSet":
            return {
                "trial_balance": "trial-balance",
                "balance_sheet": "balance-sheet",
                "income_statement": "income-statement",
                "general_ledger": "general-ledger",
                "changes_in_equity": "equity-changes",
                "direct_cash_flow": "cash-flow-direct",
                "indirect_cash_flow": "cash-flow-indirect",
                "expense_analysis": "expense-analysis",
                "cash_flow": "cash-flow-activity",
            }.get(getattr(view, "action", None))
        return {
            "JournalEntryViewSet": "journals",
            "ChartOfAccountViewSet": "accounts",
            "CostCenterViewSet": "cost-centers",
            "TaxCodeViewSet": "tax",
            "FiscalYearViewSet": "fiscal-years",
        }.get(name)
    if module == "setup":
        return {
            "CompanyMembershipViewSet": "access",
        }.get(name, "setup")
    if module == "customers":
        return "customers"
    if module == "suppliers":
        return "suppliers"
    if module == "sales":
        if name == "SalesInvoiceViewSet" and getattr(view, "action", None) == "customer_statement":
            return "party-statements"
        return "sales-workflow"
    if module == "purchasing":
        if name == "PurchaseInvoiceViewSet" and getattr(view, "action", None) == "supplier_statement":
            return "party-statements"
        return "purchasing"
    if module == "inventory":
        return "inventory"
    if module == "treasury":
        if name == "TreasuryTransactionViewSet" and getattr(view, "action", None) == "cash_flow":
            return "cash-flow-activity"
        return "treasury"
    if module == "fixed_assets":
        return "fixed-assets"
    if module == "hr":
        return "hr"
    if module == "approvals":
        return "approvals"
    if module == "reports":
        # Report actions are routed through JournalEntryViewSet as well as
        # AccountingViewSet. Resolve the URL first for every reports view so
        # screen-specific denials are enforced before serializer validation.
        routed_screen = _report_screen_key_from_request(request) if request is not None else None
        if routed_screen:
            return routed_screen
        if name == "AccountingViewSet":
            return {
                "trial_balance": "trial-balance",
                "balance_sheet": "balance-sheet",
                "income_statement": "income-statement",
                "general_ledger": "general-ledger",
                "changes_in_equity": "equity-changes",
                "direct_cash_flow": "cash-flow-direct",
                "indirect_cash_flow": "cash-flow-indirect",
                "expense_analysis": "expense-analysis",
            }.get(getattr(view, "action", None), "reports")
        return "reports"
    if module == "audit":
        return "audit"
    return None


def is_company_module_action_denied(user, request, view, company_id=None):
    """Apply explicit per-membership denials; absent rules preserve the existing role policy."""
    if not user or not user.is_authenticated or user.is_superuser:
        return False
    module, action = _module_action_for_request(request, view)
    if not module or not action:
        return False
    if company_id is None:
        company_id = _requested_company_id(request)
    if company_id is None:
        object_id = getattr(view, "kwargs", {}).get("pk")
        queryset = getattr(view, "queryset", None)
        if object_id is not None and queryset is not None:
            target = queryset.filter(pk=object_id).first()
            company_id = _resolve_object_company_id(target) if target is not None else None
    from companies.models import CompanyMembership
    memberships = CompanyMembership.objects.filter(
        user=user, is_active=True, company__is_active=True,
    )
    if company_id is not None:
        memberships = memberships.filter(company_id=company_id)
    screen = _screen_key_for_view(view, module, request)
    for denials in memberships.values_list("module_denials", flat=True):
        rules = denials or {}
        if action in rules.get(module, []):
            return True
        if screen and action in rules.get(f"screen:{screen}", []):
            return True
    return False


class CompanyRolePermission(BasePermission):
    """Company membership roles control access and writes for company modules."""

    message = "ليس لديك الدور أو الصلاحية المطلوبة لتنفيذ هذا الإجراء."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if is_company_module_action_denied(request.user, request, view):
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
                target = queryset.filter(pk=object_id).first()
                company_id = _resolve_object_company_id(target) if target is not None else None
        if (
            request.method not in SAFE_METHODS
            and company_id is None
            and CompanyMembership.objects.filter(
                user=request.user, is_active=True, company__is_active=True,
                role=CompanyMembership.Role.INTERNAL_AUDITOR,
            ).exists()
        ):
            return False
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
        company_id = _resolve_object_company_id(obj)
        if is_company_module_action_denied(request.user, request, view, company_id):
            return False
        if not _is_hr_module(view) and company_id is not None and _has_hr_only_role(request.user, company_id):
            return False
        if request.method in SAFE_METHODS:
            return True
        if company_id is None:
            return False
        if has_company_role(request.user, company_id, ("internal_auditor",)):
            return False
        roles = getattr(view, "admin_roles", ("admin",)) if getattr(view, "action", None) == "destroy" else getattr(view, "write_roles", ("admin", "accountant"))
        return has_company_role(request.user, company_id, roles)
