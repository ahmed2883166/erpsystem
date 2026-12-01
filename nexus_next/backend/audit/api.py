"""واجهات البحث والاستعراض في سجل التدقيق مع مراعاة صلاحيات المستخدم ونطاق القسم."""

from django.db.models import Q
from django.utils.dateparse import parse_date
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from companies.access import accessible_branches, is_platform_owner
from companies.models import CompanyMembership
from .models import AuditEvent


AUDIT_READ_ROLES = (
    CompanyMembership.Role.ADMIN,
    CompanyMembership.Role.ACCOUNTANT,
    CompanyMembership.Role.HR_MANAGER,
    CompanyMembership.Role.HR_AUDITOR,
    CompanyMembership.Role.INTERNAL_AUDITOR,
)
HR_RESOURCE_PREFIX = "hr/"

DOCUMENT_AUDIT_ROLE_MAP = {
    "hr": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.HR_MANAGER,
        CompanyMembership.Role.HR_AUDITOR,
        CompanyMembership.Role.HR_OFFICER,
        CompanyMembership.Role.PAYROLL_OFFICER,
        CompanyMembership.Role.ATTENDANCE_OFFICER,
    ),
    "sales": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
        CompanyMembership.Role.SALES_MANAGER,
        CompanyMembership.Role.SALES_OFFICER,
    ),
    "purchasing": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
        CompanyMembership.Role.PURCHASING_MANAGER,
        CompanyMembership.Role.PURCHASING_OFFICER,
    ),
    "inventory": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
        CompanyMembership.Role.WAREHOUSE_MANAGER,
        CompanyMembership.Role.WAREHOUSE_CLERK,
    ),
    "treasury": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
    ),
    "accounting": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
    ),
    "assets": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
    ),
    "companies": (
        CompanyMembership.Role.ADMIN,
        CompanyMembership.Role.ACCOUNTANT,
        CompanyMembership.Role.INTERNAL_AUDITOR,
    ),
}


def _scoped_audit_events(user):
    """إرجاع أحداث التدقيق التي يسمح بها دور المستخدم داخل كل شركة."""
    qs = AuditEvent.objects.select_related("actor", "company", "branch")
    if is_platform_owner(user):
        return qs.none()
    if user.is_superuser:
        return qs

    memberships = CompanyMembership.objects.filter(
        user=user,
        is_active=True,
        company__is_active=True,
        role__in=AUDIT_READ_ROLES,
    )
    admin_company_ids = memberships.filter(
        role=CompanyMembership.Role.ADMIN
    ).values_list("company_id", flat=True)
    accountant_company_ids = memberships.filter(
        role=CompanyMembership.Role.ACCOUNTANT
    ).values_list("company_id", flat=True)
    internal_auditor_company_ids = memberships.filter(
        role=CompanyMembership.Role.INTERNAL_AUDITOR
    ).values_list("company_id", flat=True)
    hr_company_ids = memberships.filter(
        role__in=(CompanyMembership.Role.HR_MANAGER, CompanyMembership.Role.HR_AUDITOR)
    ).values_list("company_id", flat=True)
    authentication_company_ids = memberships.filter(
        role__in=(CompanyMembership.Role.ADMIN, CompanyMembership.Role.ACCOUNTANT, CompanyMembership.Role.INTERNAL_AUDITOR)
    ).values_list("company_id", flat=True)

    scope = (
        Q(company_id__in=admin_company_ids)
        | (
            Q(company_id__in=accountant_company_ids)
            & ~Q(resource__startswith=HR_RESOURCE_PREFIX)
        )
        | (
            Q(company_id__in=internal_auditor_company_ids)
            & ~Q(resource__startswith=HR_RESOURCE_PREFIX)
        )
        | (
            Q(company_id__in=hr_company_ids)
            & Q(resource__startswith=HR_RESOURCE_PREFIX)
        )
        | Q(
            company__isnull=True,
            actor__company_memberships__company_id__in=authentication_company_ids,
            actor__company_memberships__is_active=True,
            resource__in=("authentication.login", "authentication.logout"),
        )
    )
    return qs.filter(scope).filter(
        Q(branch__isnull=True) | Q(branch__in=accessible_branches(user))
    ).distinct().order_by("-created_at", "-pk")


class AuditEventListView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        qs = _scoped_audit_events(request.user)
        is_global_admin = request.user.is_superuser and not is_platform_owner(request.user)

        company_raw = request.query_params.get("company")
        if company_raw:
            if not company_raw.isdigit() or int(company_raw) <= 0:
                raise ValidationError({"company": "معرّف الشركة غير صحيح."})
            company_id = int(company_raw)
            if not is_global_admin and not CompanyMembership.objects.filter(
                user=request.user,
                company_id=company_id,
                is_active=True,
                company__is_active=True,
                role__in=AUDIT_READ_ROLES,
            ).exists():
                raise PermissionDenied("لا تملك صلاحية مراجعة سجل هذه الشركة.")
            if not is_global_admin:
                qs = qs.filter(
                    Q(company_id=company_id)
                    | Q(
                        company__isnull=True,
                        actor__company_memberships__company_id=company_id,
                        actor__company_memberships__is_active=True,
                        actor__company_memberships__role__in=(
                            CompanyMembership.Role.ADMIN,
                            CompanyMembership.Role.ACCOUNTANT,
                            CompanyMembership.Role.INTERNAL_AUDITOR,
                        ),
                        resource__in=("authentication.login", "authentication.logout"),
                    )
                )
            else:
                qs = qs.filter(company_id=company_id)

        branch_raw = request.query_params.get("branch")
        if branch_raw:
            if not branch_raw.isdigit() or int(branch_raw) <= 0:
                raise ValidationError({"branch": "معرّف الفرع غير صحيح."})
            branch_id = int(branch_raw)
            if not is_global_admin and not accessible_branches(
                request.user, int(company_raw) if company_raw else None
            ).filter(pk=branch_id).exists():
                raise PermissionDenied("لا تملك صلاحية مراجعة سجل هذا الفرع.")
            qs = qs.filter(branch_id=branch_id)

        resource = request.query_params.get("resource")
        if resource:
            qs = qs.filter(resource__icontains=resource[:180])
        object_id = request.query_params.get("object_id")
        if object_id:
            qs = qs.filter(object_id=object_id[:80])
        document = request.query_params.get("document")
        if document:
            document = document[:100]
            document_fields = (
                "invoice_number", "order_number", "request_number", "receipt_number",
                "delivery_number", "quotation_number", "entry_number", "document_number",
            )
            document_query = Q()
            for field in document_fields:
                document_query |= Q(**{f"metadata__after__{field}__icontains": document})
                document_query |= Q(**{f"metadata__before__{field}__icontains": document})
            qs = qs.filter(document_query)
        department = request.query_params.get("department")
        if department:
            if not department.isdigit():
                raise ValidationError({"department": "معرّف القسم غير صحيح."})
            department_id = int(department)
            qs = qs.filter(
                Q(metadata__after__department_id=department_id)
                | Q(metadata__before__department_id=department_id)
            )
        actor = request.query_params.get("actor")
        if actor:
            qs = qs.filter(
                Q(actor_username_snapshot__icontains=actor)
                | Q(actor_name_snapshot__icontains=actor)
                | Q(actor__username__icontains=actor)
            )

        action = request.query_params.get("action")
        if action:
            if action not in AuditEvent.Action.values:
                raise ValidationError({"action": "نوع العملية غير صحيح."})
            qs = qs.filter(action=action)

        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        if date_from:
            parsed = parse_date(date_from)
            if not parsed:
                raise ValidationError({"date_from": "استخدم YYYY-MM-DD."})
            qs = qs.filter(created_at__date__gte=parsed)
        if date_to:
            parsed = parse_date(date_to)
            if not parsed:
                raise ValidationError({"date_to": "استخدم YYYY-MM-DD."})
            qs = qs.filter(created_at__date__lte=parsed)

        limit_raw = request.query_params.get("limit", "50")
        offset_raw = request.query_params.get("offset", "0")
        if not limit_raw.isdigit():
            raise ValidationError({"limit": "الحد يجب أن يكون رقمًا."})
        if not offset_raw.isdigit():
            raise ValidationError({"offset": "بداية الصفحة يجب أن تكون رقمًا غير سالب."})
        limit = min(max(int(limit_raw), 1), 200)
        offset = int(offset_raw)
        total_count = qs.count()
        events = qs[offset:offset + limit]
        return Response({
            "count": total_count,
            "results": [{
                "id": event.pk,
                "request_id": str(event.request_id),
                "created_at": event.created_at,
                "actor_id": event.actor_id,
                "actor_username": event.actor_username_snapshot or None,
                "actor": event.actor_name_snapshot or ("الاسم التاريخي غير محفوظ" if event.actor_id else "مستخدم غير مسجل"),
                "company_id": event.company_id,
                "company": event.company.name_ar if event.company else None,
                "branch_id": event.branch_id,
                "branch": event.branch.name_ar if event.branch else None,
                "action": event.action,
                "resource": event.resource,
                "object_id": event.object_id,
                "http_method": event.http_method,
                "status_code": event.status_code,
                "succeeded": event.succeeded,
                "ip_address": event.ip_address,
                "user_agent": event.user_agent,
                "metadata": event.metadata,
            } for event in events],
        })


class DocumentAuditHistoryView(APIView):
    """Return the immutable event timeline for one exact document identity."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        company_raw = request.query_params.get("company", "")
        object_id = request.query_params.get("object_id", "").strip()
        document_type = request.query_params.get("document_type", "").strip().lower()
        if not company_raw.isdigit() or int(company_raw) <= 0:
            raise ValidationError({"company": "معرّف الشركة غير صحيح."})
        if not object_id or len(object_id) > 80:
            raise ValidationError({"object_id": "معرّف المستند غير صحيح."})
        if not document_type or len(document_type) > 100 or "." not in document_type:
            raise ValidationError({"document_type": "نوع المستند غير صحيح."})

        company_id = int(company_raw)
        is_platform_owner_user = is_platform_owner(request.user)
        if is_platform_owner_user:
            raise PermissionDenied("مالك المنصة لا يطّلع على سجلات مستندات الشركات.")
        is_global_admin = request.user.is_superuser and not is_platform_owner_user
        membership = None
        if not is_global_admin and not is_platform_owner_user:
            membership = CompanyMembership.objects.filter(
                user=request.user,
                company_id=company_id,
                is_active=True,
                company__is_active=True,
            ).first()
            if membership is None:
                raise PermissionDenied("لا تملك صلاحية عرض مستندات هذه الشركة.")
            document_area = document_type.split(".", 1)[0]
            allowed_roles = DOCUMENT_AUDIT_ROLE_MAP.get(document_area)
            if allowed_roles is None or membership.role not in allowed_roles:
                raise PermissionDenied("لا تملك صلاحية عرض سجل هذا النوع من المستندات.")

        events = AuditEvent.objects.select_related("actor", "company", "branch").filter(
            company_id=company_id,
            object_id=object_id,
            metadata__document_type=document_type,
        )
        if not is_global_admin and not is_platform_owner_user:
            events = events.filter(
                Q(branch__isnull=True) | Q(branch__in=accessible_branches(request.user, company_id))
            )
        if document_type.startswith("hr.") and not is_global_admin:
            events = events.filter(resource__startswith=HR_RESOURCE_PREFIX)
        elif membership and membership.role != CompanyMembership.Role.ADMIN:
            events = events.exclude(resource__startswith=HR_RESOURCE_PREFIX)
        events = events.order_by("created_at", "pk")
        limit_raw = request.query_params.get("limit", "100")
        offset_raw = request.query_params.get("offset", "0")
        if not limit_raw.isdigit() or not offset_raw.isdigit():
            raise ValidationError({"pagination": "قيم limit و offset يجب أن تكون أرقامًا غير سالبة."})
        limit = min(max(int(limit_raw), 1), 200)
        offset = int(offset_raw)
        total_count = events.count()
        return Response({
            "count": total_count,
            "results": [{
                "id": event.pk,
                "request_id": str(event.request_id),
                "created_at": event.created_at,
                "actor_id": event.actor_id,
                "actor_username": event.actor_username_snapshot or None,
                "actor": event.actor_name_snapshot or ("الاسم التاريخي غير محفوظ" if event.actor_id else "مستخدم غير مسجل"),
                "company_id": event.company_id,
                "company": event.company.name_ar if event.company else None,
                "branch_id": event.branch_id,
                "branch": event.branch.name_ar if event.branch else None,
                "action": event.action,
                "resource": event.resource,
                "object_id": event.object_id,
                "http_method": event.http_method,
                "status_code": event.status_code,
                "succeeded": event.succeeded,
                "metadata": event.metadata,
            } for event in events[offset:offset + limit]],
        })
