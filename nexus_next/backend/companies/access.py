from django.db import connection
from django.db.models import F, Q
from rest_framework.exceptions import ValidationError

from .models import Branch, Company, CompanyMembership


def parse_company_param(request):
    """قراءة مرشح الشركة من الاستعلام وإرجاع 400 عند تمرير معرّف غير صالح."""
    raw = request.query_params.get("company")
    if raw in (None, ""):
        return None
    try:
        company_id = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({"company": "معرّف الشركة غير صالح."}) from None
    if company_id <= 0:
        raise ValidationError({"company": "معرّف الشركة غير صالح."})
    return company_id


def accessible_companies(user):
    """إرجاع الشركات التي يحق للمستخدم الوصول إليها وفق عضوياته وصلاحياته."""
    if is_platform_owner(user):
        return Company.objects.none()
    if user.is_superuser:
        return Company.objects.filter(is_active=True)
    return Company.objects.filter(
        memberships__user=user,
        memberships__is_active=True,
        is_active=True,
    ).distinct()


def accessible_branches(user, company_id=None):
    """إرجاع الفروع المتاحة للمستخدم مع إمكانية حصر النتائج في شركة محددة."""
    if is_platform_owner(user):
        return Branch.objects.none()
    if user.is_superuser:
        qs = Branch.objects.filter(is_active=True, company__is_active=True)
        return qs.filter(company_id=company_id) if company_id else qs

    memberships = CompanyMembership.objects.filter(
        user=user, is_active=True, company__is_active=True
    )
    if company_id:
        memberships = memberships.filter(company_id=company_id)
    all_company_ids = memberships.filter(all_branches=True).values("company_id")
    explicit_branch_ids = memberships.filter(
        all_branches=False, branches__company_id=F("company_id")
    ).values("branches__id")
    return Branch.objects.filter(
        Q(company_id__in=all_company_ids) | Q(id__in=explicit_branch_ids),
        is_active=True,
        company__is_active=True,
    ).distinct()


def can_access_company(user, company_id):
    """التحقق من امتلاك المستخدم حق الوصول إلى الشركة المحددة."""
    return not is_platform_owner(user) and (user.is_superuser or accessible_companies(user).filter(pk=company_id).exists())


def has_company_wide_branch_access(user, company_id):
    """التحقق من أن المستخدم يرى كل الفروع النشطة قبل كشف أرصدة حسابات الشركة العامة."""
    if is_platform_owner(user):
        return False
    if user.is_superuser:
        return True
    active_branch_ids = list(
        Branch.objects.filter(company_id=company_id, is_active=True).values_list("id", flat=True)
    )
    if not active_branch_ids:
        return False
    accessible_ids = accessible_branches(user, company_id).filter(
        pk__in=active_branch_ids
    ).count()
    return accessible_ids == len(active_branch_ids)


def can_access_branch(user, branch_id, company_id=None):
    """التحقق من صلاحية المستخدم على الفرع مع مراعاة نطاق الشركة."""
    return accessible_branches(user, company_id).filter(pk=branch_id).exists()


def has_company_role(user, company_id, roles):
    """التحقق من أن دور عضوية المستخدم ضمن الأدوار المسموح بها."""
    if is_platform_owner(user):
        return False
    if user.is_superuser:
        return True
    return CompanyMembership.objects.filter(
        user=user,
        company_id=company_id,
        is_active=True,
        company__is_active=True,
        role__in=roles,
    ).exists()


def is_platform_owner(user):
    """التحقق من هوية مالك المنصة دون منح صلاحيات تشغيلية داخل الشركات."""
    if not user or not user.is_authenticated or not user.is_active:
        return False
    from .models import PlatformOwner
    return PlatformOwner.objects.filter(user=user, is_active=True).exists()



def resolve_warehouse_branch(company, warehouse):
    """توحيد الفرع المحاسبي للمخزن بين التحقق والترحيل."""
    branch = warehouse.branch if warehouse.branch_id else None
    if branch:
        return branch
    branch = Branch.objects.filter(
        company=company, is_active=True, is_head_office=True,
    ).first()
    if not branch:
        branch = Branch.objects.filter(
            company=company, is_active=True,
        ).order_by("code", "pk").first()
    return branch


def acquire_fiscal_year_lock(fiscal_year, *, shared):
    """Coordinate journal posting with fiscal-year and period closure on PostgreSQL.

    Posting takes a transaction-scoped shared lock; closure/reopening takes the
    matching exclusive lock. Other database engines retain their row-lock
    fallback in the calling service.
    """
    if connection.vendor != "postgresql":
        return False
    lock_key = f"admrail:fiscal-year:{fiscal_year.company_id}:{fiscal_year.pk}"
    function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {function}(hashtextextended(%s, 0))", [lock_key])
    return True


def ensure_fiscal_period_open(fiscal_year, target_date, branch_id=None):
    """Enforce company-wide and optional branch-specific period locks."""
    from django.core.exceptions import ValidationError
    from .models import FiscalPeriod

    periods = FiscalPeriod.objects.filter(fiscal_year_id=fiscal_year.pk)
    if not periods.exists():
        return None

    checks = []
    company_periods = periods.filter(branch__isnull=True)
    if company_periods.exists():
        company_period = company_periods.filter(
            start_date__lte=target_date, end_date__gte=target_date
        ).first()
        if company_period is None:
            raise ValidationError("لا توجد فترة شهرية عامة تغطي تاريخ المستند داخل السنة المالية.")
        checks.append(company_period)

    branch_periods = periods.filter(branch_id=branch_id) if branch_id else FiscalPeriod.objects.none()
    if branch_periods.exists():
        branch_period = branch_periods.filter(
            start_date__lte=target_date, end_date__gte=target_date
        ).first()
        if branch_period is None:
            raise ValidationError("لا توجد فترة شهرية معتمدة لهذا الفرع تغطي تاريخ المستند.")
        checks.append(branch_period)

    if not company_periods.exists() and not branch_periods.exists():
        # Older companies without generated monthly periods keep their legacy behavior.
        return None
    for period in checks:
        if period.status != FiscalPeriod.Status.OPEN:
            scope = f" للفرع {period.branch.code}" if period.branch_id else ""
            raise ValidationError(
                f"الفترة المالية {period.name}{scope} مغلقة؛ لا يمكن التعديل أو الترحيل بأثر رجعي."
            )
    return checks[-1] if checks else None
