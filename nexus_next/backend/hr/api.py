import uuid
from calendar import monthrange
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ImproperlyConfigured, ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django_filters.rest_framework import DjangoFilterBackend
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import decorators, response, status, viewsets
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.exceptions import PermissionDenied, ValidationError
from accounting.permissions import WarehouseClerkExcludedPermission

from accounting.permissions import CompanyRolePermission
from companies.models import CompanyMembership, FiscalYear
from treasury.models import TreasuryAccount, TreasuryTransaction
from treasury.services import post_treasury_transaction
from approvals.models import FinancialApprovalRequest
from approvals.services import refresh_financial_approval

from companies.access import accessible_branches, accessible_companies, can_access_branch, can_access_company, has_company_role, is_platform_owner
from .models import (
    AttendanceRecord, Department, Employee, EmployeeBonusRun, EmployeeBonusLine, EndOfServiceRuleSet, EndOfServiceSettlement, EmployeeBusinessTrip, EmployeeDisciplinaryAction, EmployeeComponent, EmployeeLoan, EmployeeSalaryHistory, EmployeeFamilyMember, EmployeeContract, EmployeeEmploymentEvent, LoanInstallment,
    JobGrade, JobPosition, LeaveRequest, EmployeeLeaveBalance, PayrollComponent, PayrollCycle, PayrollResult,
    PayrollRuleSet, RecruitmentRequest, RecruitmentCandidate, RecruitmentInterview, RecruitmentOffer, EmployeeInsuranceEvent, EmployeeBenefit,
    SalaryIncreaseDecision,
)
from .serializers import (
    AttendanceRecordSerializer, DepartmentSerializer, EndOfServiceRuleSetSerializer, EndOfServiceSettlementSerializer, EmployeeBusinessTripSerializer, EmployeeDisciplinaryActionSerializer, EmployeeComponentSerializer, EmployeeFamilyMemberSerializer, EmployeeContractSerializer, EmployeeEmploymentEventSerializer,
    EmployeeLoanSerializer, EmployeeSerializer, EmployeeBonusRunSerializer, JobPositionSerializer, LoanInstallmentSerializer,
    LeaveRequestSerializer, EmployeeLeaveBalanceSerializer, EmployeeSalaryHistorySerializer, JobGradeSerializer, PayrollComponentSerializer, PayrollCycleSerializer,
    PayrollResultSerializer, PayrollRuleSetSerializer, RecruitmentRequestSerializer, RecruitmentCandidateSerializer,
    SalaryIncreaseDecisionSerializer,
    RecruitmentInterviewSerializer, RecruitmentOfferSerializer, EmployeeInsuranceEventSerializer, EmployeeBenefitSerializer,
)
from .services import salary_for_date, money, calculate_payroll_cycle, post_payroll_cycle, prepare_payroll_payment, complete_payroll_payment, cancel_payroll_payment_preparation
from .security import sensitive_value_hash


def _scope_employee_records(queryset, user, employee_path="employee", hr_roles=("admin", "accountant")):
    """Limit sensitive HR records to HR-capable company roles, the employee, or their manager."""
    if is_platform_owner(user):
        return queryset.none()
    if user.is_superuser:
        return queryset
    queryset = queryset.filter(
        **{
            f"{employee_path}__company__in": accessible_companies(user),
            f"{employee_path}__branch__in": accessible_branches(user),
        }
    )
    hr_company_ids = CompanyMembership.objects.filter(
        user=user,
        is_active=True,
        role__in=hr_roles,
    ).values("company_id")
    return queryset.filter(
        Q(**{f"{employee_path}__company_id__in": hr_company_ids})
        | Q(**{f"{employee_path}__user_id": user.pk})
        | Q(**{f"{employee_path}__manager__user_id": user.pk})
    )


class CompanyScopedViewSet(viewsets.ModelViewSet):
    permission_classes = (CompanyRolePermission,)
    write_roles = ("admin", "accountant")
    admin_roles = ("admin",)
    read_roles = None

    def get_queryset(self):
        """تجهيز السجلات المسموح بعرضها بعد تطبيق نطاق الشركة والفرع."""
        if self.request.user.is_superuser and not is_platform_owner(self.request.user):
            return self.queryset
        queryset = self.queryset.filter(company__in=accessible_companies(self.request.user))
        if self.read_roles is not None:
            allowed_companies = CompanyMembership.objects.filter(
                user=self.request.user, is_active=True, role__in=self.read_roles,
            ).values("company_id")
            queryset = queryset.filter(company_id__in=allowed_companies)
        return queryset

    def check_company_write(self, company_id, roles=None):
        """التحقق من دور المستخدم قبل تعديل بيانات الشركة أو المرتبات."""
        roles = roles or self.write_roles
        if not can_access_company(self.request.user, company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة المحددة.")
        if not has_company_role(self.request.user, company_id, roles):
            raise PermissionDenied("تحتاج إلى صلاحية مدير الشركة أو المحاسب.")

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        self.check_company_write(serializer.validated_data["company"].pk)
        serializer.save()

    def perform_update(self, serializer):
        """حفظ التعديلات المسموح بها بعد إعادة فحص نطاق السجل."""
        company = serializer.validated_data.get("company", serializer.instance.company)
        self.check_company_write(company.pk)
        serializer.save()

    def perform_destroy(self, instance):
        """حذف أو تعطيل السجل وفق قيود الارتباط والحالة المالية."""
        self.check_company_write(instance.company_id, roles=self.admin_roles)
        if hasattr(instance, "status") and instance.status not in ("draft", "pending"):
            raise ValidationError("لا يمكن حذف سجل معتمد أو مرحّل؛ استخدم إجراء تصحيح موثق.")
        instance.delete()


class EmployeeScopedViewSet(viewsets.ModelViewSet):
    permission_classes = (WarehouseClerkExcludedPermission,)
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")

    def get_queryset(self):
        """Restrict confidential employee records to authorized HR roles or the employee/manager."""
        qs = _scope_employee_records(self.queryset, self.request.user, hr_roles=self.read_roles)
        company_id = self.request.query_params.get("company")
        if company_id:
            qs = qs.filter(employee__company_id=company_id)
        return qs

    def check_employee_write(self, employee, admin_only=False):
        """التحقق من صلاحية المستخدم لتعديل ملف الموظف أو مستنداته."""
        roles = self.admin_roles if admin_only else self.write_roles
        if not can_access_company(self.request.user, employee.company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة.")
        if not has_company_role(self.request.user, employee.company_id, roles):
            raise PermissionDenied("لا تملك صلاحية تعديل سجلات الموظف.")
        if not can_access_branch(self.request.user, employee.branch_id, employee.company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        self.check_employee_write(serializer.validated_data["employee"])
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        """حفظ التعديلات المسموح بها بعد إعادة فحص نطاق السجل."""
        employee = serializer.validated_data.get("employee", serializer.instance.employee)
        self.check_employee_write(employee)
        serializer.save()

    def perform_destroy(self, instance):
        """حذف أو تعطيل السجل وفق قيود الارتباط والحالة المالية."""
        self.check_employee_write(instance.employee, admin_only=True)
        instance.delete()




class EmployeeFamilyMemberViewSet(EmployeeScopedViewSet):
    queryset = EmployeeFamilyMember.objects.select_related(
        "employee", "employee__company", "employee__manager",
    ).all()
    serializer_class = EmployeeFamilyMemberSerializer
    filterset_fields = ("employee", "relation", "is_dependent")
    search_fields = ("full_name", "phone")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        serializer.save()


class EmployeeContractViewSet(EmployeeScopedViewSet):
    queryset = EmployeeContract.objects.select_related(
        "employee", "employee__company", "employee__currency", "currency",
    ).all()
    serializer_class = EmployeeContractSerializer
    filterset_fields = ("employee", "status", "contract_type")
    ordering_fields = ("start_date", "end_date", "created_at")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.status != EmployeeContract.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل عقد غير مسودة؛ أنشئ ملحقًا أو نسخة عقد جديدة.")
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        self.check_employee_write(instance.employee, admin_only=True)
        if instance.status != EmployeeContract.Status.DRAFT:
            raise ValidationError("لا يمكن حذف عقد غير مسودة.")
        instance.delete()


class EmployeeEmploymentEventViewSet(EmployeeScopedViewSet):
    http_method_names = ("get", "post", "head", "options")
    queryset = EmployeeEmploymentEvent.objects.select_related(
        "employee", "employee__company", "previous_branch", "new_branch",
        "previous_department", "new_department", "previous_position", "new_position",
    ).all()
    serializer_class = EmployeeEmploymentEventSerializer
    filterset_fields = ("employee", "event_type", "effective_date")
    ordering_fields = ("effective_date", "created_at")
    http_method_names = ("get", "post", "head", "options")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee, admin_only=True)
        serializer.save(created_by=self.request.user)



def _remaining_approved_recruitment_reservations(position_id, exclude_request_id=None):
    """Count only unfilled places reserved by other approved requests."""
    requests = RecruitmentRequest.objects.filter(
        position_id=position_id, status=RecruitmentRequest.Status.APPROVED,
    ).prefetch_related("candidates")
    if exclude_request_id is not None:
        requests = requests.exclude(pk=exclude_request_id)
    return sum(
        max(
            item.headcount - sum(1 for candidate in item.candidates.all() if candidate.stage == RecruitmentCandidate.Stage.HIRED),
            0,
        )
        for item in requests
    )


class RecruitmentRequestViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = RecruitmentRequest.objects.select_related(
        "company", "branch", "department", "position", "requested_by", "approved_by",
    ).all()
    serializer_class = RecruitmentRequestSerializer
    filterset_fields = ("company", "branch", "department", "position", "status")
    search_fields = ("position__name_ar", "justification")
    ordering_fields = ("created_at", "target_date", "status")

    def perform_create(self, serializer):
        company = serializer.validated_data["company"]
        branch = serializer.validated_data["branch"]
        self.check_company_write(company.pk)
        if not can_access_branch(self.request.user, branch.pk, company.pk):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع طلب التوظيف.")
        serializer.save(requested_by=self.request.user)

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            qs = qs.filter(branch__in=accessible_branches(self.request.user))
        return qs

    def perform_destroy(self, instance):
        self.check_company_write(instance.company_id, roles=("admin",))
        if instance.status != RecruitmentRequest.Status.DRAFT:
            raise ValidationError("لا يمكن حذف طلب تم إرساله للاعتماد؛ استخدم إجراء الإغلاق أو الرفض.")
        instance.delete()

    def perform_update(self, serializer):
        if serializer.instance.status != RecruitmentRequest.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل طلب توظيف بعد إرساله للاعتماد.")
        branch = serializer.validated_data.get("branch", serializer.instance.branch)
        company = serializer.validated_data.get("company", serializer.instance.company)
        self.check_company_write(company.pk)
        if not can_access_branch(self.request.user, branch.pk, company.pk):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع طلب التوظيف.")
        serializer.save()

    @decorators.action(detail=True, methods=("post",))
    def submit(self, request, pk=None):
        item = self.get_object()
        self.check_company_write(item.company_id)
        if item.status != RecruitmentRequest.Status.DRAFT:
            raise ValidationError("لا يمكن إرسال الطلب إلا من حالة المسودة.")
        item.status = RecruitmentRequest.Status.PENDING
        item.save(update_fields=("status", "updated_at"))
        return response.Response(self.get_serializer(item).data)

    @decorators.action(detail=True, methods=("post",))
    def approve(self, request, pk=None):
        item = self.get_object()
        self.check_company_write(item.company_id, roles=("admin", "hr_manager"))
        if item.status != RecruitmentRequest.Status.PENDING:
            raise ValidationError("لا يمكن اعتماد إلا طلب قيد المراجعة.")
        with transaction.atomic():
            position = JobPosition.objects.select_for_update().get(pk=item.position_id)
            active_count = Employee.objects.filter(
                company_id=item.company_id, position_id=position.pk, status=Employee.Status.ACTIVE,
            ).count()
            reserved_count = _remaining_approved_recruitment_reservations(position.pk, exclude_request_id=item.pk)
            if active_count + reserved_count + item.headcount > position.approved_headcount:
                raise ValidationError("العدد المطلوب يتجاوز الطاقة الوظيفية المتاحة والمعتمدة لهذا المسمى.")
            item.status = RecruitmentRequest.Status.APPROVED
            item.approved_by = request.user
            item.approved_at = timezone.now()
            item.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
        return response.Response(self.get_serializer(item).data)

    @decorators.action(detail=True, methods=("post",))
    def reject(self, request, pk=None):
        item = self.get_object()
        self.check_company_write(item.company_id, roles=("admin", "hr_manager"))
        if item.status != RecruitmentRequest.Status.PENDING:
            raise ValidationError("لا يمكن رفض إلا طلب قيد المراجعة.")
        item.status = RecruitmentRequest.Status.REJECTED
        item.approved_by = request.user
        item.approved_at = timezone.now()
        item.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
        return response.Response(self.get_serializer(item).data)

    @decorators.action(detail=True, methods=("post",))
    def close(self, request, pk=None):
        item = self.get_object()
        self.check_company_write(item.company_id, roles=("admin",))
        if item.status != RecruitmentRequest.Status.APPROVED:
            raise ValidationError("لا يمكن إغلاق إلا طلب توظيف معتمد.")
        item.status = RecruitmentRequest.Status.CLOSED
        item.save(update_fields=("status", "updated_at"))
        return response.Response(self.get_serializer(item).data)


class RecruitmentScopedViewSet(viewsets.ModelViewSet):
    permission_classes = (WarehouseClerkExcludedPermission,)
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")

    def get_queryset(self):
        if self.request.user.is_superuser and not is_platform_owner(self.request.user):
            return self.queryset
        hr_companies = CompanyMembership.objects.filter(
            user=self.request.user, is_active=True, role__in=self.read_roles,
        ).values("company_id")
        if self.scope_via_candidate:
            return self.queryset.filter(
                candidate__request__company__in=hr_companies,
                candidate__request__branch__in=accessible_branches(self.request.user),
            )
        return self.queryset.filter(
            request__company__in=hr_companies,
            request__branch__in=accessible_branches(self.request.user),
        )

    def check_recruitment_write(self, company_id, branch_id=None, admin_only=False):
        roles = self.admin_roles if admin_only else self.write_roles
        if not can_access_company(self.request.user, company_id) or not has_company_role(self.request.user, company_id, roles):
            raise PermissionDenied("لا تملك صلاحية إدارة التوظيف في هذه الشركة.")
        if branch_id and not can_access_branch(self.request.user, branch_id, company_id):
            raise PermissionDenied("لا تملك صلاحية إدارة التوظيف في هذا الفرع.")


class RecruitmentCandidateViewSet(RecruitmentScopedViewSet):
    scope_via_candidate = False
    queryset = RecruitmentCandidate.objects.select_related("request", "request__company", "request__branch", "request__position").all()
    serializer_class = RecruitmentCandidateSerializer
    filterset_fields = ("request", "request__company", "stage")
    search_fields = ("full_name", "email", "phone")
    ordering_fields = ("created_at", "stage")

    def perform_create(self, serializer):
        item = serializer.validated_data["request"]
        self.check_recruitment_write(item.company_id, item.branch_id)
        serializer.save()

    def perform_update(self, serializer):
        item = serializer.validated_data.get("request", serializer.instance.request)
        self.check_recruitment_write(item.company_id, item.branch_id)
        serializer.save()

    def perform_destroy(self, instance):
        self.check_recruitment_write(instance.request.company_id, instance.request.branch_id, admin_only=True)
        if hasattr(instance, "offer") or instance.employee_id or instance.interviews.exists():
            raise ValidationError("لا يمكن حذف مرشح له مقابلات أو عرض وظيفي أو ملف موظف؛ غيّر حالته بدلًا من الحذف.")
        instance.delete()

    @decorators.action(detail=True, methods=("post",))
    def advance(self, request, pk=None):
        candidate = self.get_object()
        self.check_recruitment_write(candidate.request.company_id, candidate.request.branch_id)
        target = request.data.get("stage")
        allowed = {
            RecruitmentCandidate.Stage.APPLIED: (RecruitmentCandidate.Stage.SCREENING, RecruitmentCandidate.Stage.REJECTED, RecruitmentCandidate.Stage.WITHDRAWN),
            RecruitmentCandidate.Stage.SCREENING: (RecruitmentCandidate.Stage.INTERVIEW, RecruitmentCandidate.Stage.REJECTED, RecruitmentCandidate.Stage.WITHDRAWN),
            RecruitmentCandidate.Stage.INTERVIEW: (RecruitmentCandidate.Stage.REJECTED, RecruitmentCandidate.Stage.WITHDRAWN),
        }
        if target not in allowed.get(candidate.stage, ()):
            raise ValidationError("الانتقال المطلوب غير مسموح؛ التعيين يتم من العرض المقبول فقط.")
        candidate.stage = target
        candidate.save(update_fields=("stage", "updated_at"))
        return response.Response(self.get_serializer(candidate).data)


class RecruitmentInterviewViewSet(RecruitmentScopedViewSet):
    scope_via_candidate = True
    queryset = RecruitmentInterview.objects.select_related("candidate", "candidate__request", "candidate__request__company", "interviewer").all()
    serializer_class = RecruitmentInterviewSerializer
    filterset_fields = ("candidate", "candidate__request__company", "result")
    ordering_fields = ("scheduled_at", "created_at")

    def perform_create(self, serializer):
        candidate = serializer.validated_data["candidate"]
        self.check_recruitment_write(candidate.request.company_id, candidate.request.branch_id)
        serializer.save(interviewer=self.request.user)

    def perform_update(self, serializer):
        self.check_recruitment_write(serializer.instance.candidate.request.company_id, serializer.instance.candidate.request.branch_id)
        serializer.save()

    def perform_destroy(self, instance):
        self.check_recruitment_write(instance.candidate.request.company_id, instance.candidate.request.branch_id, admin_only=True)
        instance.delete()


class RecruitmentOfferViewSet(RecruitmentScopedViewSet):
    scope_via_candidate = True
    queryset = RecruitmentOffer.objects.select_related("candidate", "candidate__request", "candidate__request__company", "currency").all()
    serializer_class = RecruitmentOfferSerializer
    filterset_fields = ("candidate", "candidate__request__company", "status", "contract_type")
    ordering_fields = ("created_at", "proposed_start_date")

    def perform_create(self, serializer):
        candidate = serializer.validated_data["candidate"]
        self.check_recruitment_write(candidate.request.company_id, candidate.request.branch_id, admin_only=True)
        if candidate.stage != RecruitmentCandidate.Stage.INTERVIEW:
            raise ValidationError("يجب أن يكون المرشح في مرحلة المقابلة قبل إصدار العرض.")
        serializer.save()
        candidate.stage = RecruitmentCandidate.Stage.OFFER
        candidate.save(update_fields=("stage", "updated_at"))

    def perform_update(self, serializer):
        candidate = serializer.instance.candidate
        self.check_recruitment_write(candidate.request.company_id, candidate.request.branch_id, admin_only=True)
        if serializer.instance.status != RecruitmentOffer.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل عرض تم إرساله أو الرد عليه.")
        serializer.save()

    def perform_destroy(self, instance):
        self.check_recruitment_write(instance.candidate.request.company_id, instance.candidate.request.branch_id, admin_only=True)
        if instance.status != RecruitmentOffer.Status.DRAFT:
            raise ValidationError("لا يمكن حذف عرض تم إرساله أو الرد عليه.")
        instance.delete()

    @decorators.action(detail=True, methods=("post",))
    def send(self, request, pk=None):
        offer = self.get_object()
        self.check_recruitment_write(offer.candidate.request.company_id, offer.candidate.request.branch_id, admin_only=True)
        if offer.status != RecruitmentOffer.Status.DRAFT:
            raise ValidationError("لا يمكن إرسال إلا عرض في حالة المسودة.")
        if offer.expires_on and offer.expires_on < timezone.localdate():
            raise ValidationError("انتهت صلاحية العرض قبل إرساله.")
        offer.status = RecruitmentOffer.Status.SENT
        offer.save(update_fields=("status",))
        return response.Response(self.get_serializer(offer).data)

    @decorators.action(detail=True, methods=("post",))
    def accept(self, request, pk=None):
        offer = self.get_object()
        self.check_recruitment_write(offer.candidate.request.company_id, offer.candidate.request.branch_id, admin_only=True)
        if offer.status != RecruitmentOffer.Status.SENT:
            raise ValidationError("لا يمكن قبول إلا عرض تم إرساله.")
        if offer.expires_on and offer.expires_on < timezone.localdate():
            offer.status = RecruitmentOffer.Status.EXPIRED
            offer.save(update_fields=("status",))
            return response.Response(self.get_serializer(offer).data, status=status.HTTP_409_CONFLICT)
        offer.status = RecruitmentOffer.Status.ACCEPTED
        offer.accepted_at = timezone.now()
        offer.save(update_fields=("status", "accepted_at"))
        return response.Response(self.get_serializer(offer).data)

    @decorators.action(detail=True, methods=("post",))
    def decline(self, request, pk=None):
        offer = self.get_object()
        self.check_recruitment_write(offer.candidate.request.company_id, offer.candidate.request.branch_id, admin_only=True)
        if offer.status != RecruitmentOffer.Status.SENT:
            raise ValidationError("لا يمكن رفض إلا عرض تم إرساله.")
        offer.status = RecruitmentOffer.Status.DECLINED
        offer.save(update_fields=("status",))
        offer.candidate.stage = RecruitmentCandidate.Stage.REJECTED
        offer.candidate.save(update_fields=("stage", "updated_at"))
        return response.Response(self.get_serializer(offer).data)

    @decorators.action(detail=True, methods=("post",))
    def reopen(self, request, pk=None):
        offer = self.get_object()
        self.check_recruitment_write(offer.candidate.request.company_id, offer.candidate.request.branch_id, admin_only=True)
        if offer.status != RecruitmentOffer.Status.EXPIRED:
            raise ValidationError("يمكن إعادة فتح العرض المنتهي فقط.")
        offer.status = RecruitmentOffer.Status.DRAFT
        offer.save(update_fields=("status",))
        return response.Response(self.get_serializer(offer).data)

    @decorators.action(detail=True, methods=("post",))
    def hire(self, request, pk=None):
        offer = self.get_object()
        candidate = offer.candidate
        recruitment = candidate.request
        self.check_recruitment_write(recruitment.company_id, recruitment.branch_id, admin_only=True)
        if offer.status != RecruitmentOffer.Status.ACCEPTED:
            raise ValidationError("يجب قبول العرض أولًا قبل إنشاء ملف الموظف.")
        if candidate.employee_id or candidate.stage == RecruitmentCandidate.Stage.HIRED:
            raise ValidationError("تم تحويل هذا المرشح إلى موظف بالفعل.")
        with transaction.atomic():
            offer = RecruitmentOffer.objects.select_for_update().get(pk=offer.pk)
            candidate = RecruitmentCandidate.objects.select_for_update(of=("self",)).select_related(
                "request", "request__company", "request__branch", "request__department", "request__position",
            ).get(pk=candidate.pk)
            recruitment = candidate.request
            if offer.status != RecruitmentOffer.Status.ACCEPTED or candidate.employee_id:
                raise ValidationError("تم تغيير حالة العرض أو تحويل المرشح بالفعل؛ حدّث البيانات.")
            position = JobPosition.objects.select_for_update().get(pk=recruitment.position_id)
            active_count = Employee.objects.filter(
                company_id=recruitment.company_id, position_id=position.pk, status=Employee.Status.ACTIVE,
            ).count()
            other_reserved = _remaining_approved_recruitment_reservations(position.pk, exclude_request_id=recruitment.pk)
            if active_count + other_reserved >= position.approved_headcount:
                raise ValidationError("لا توجد طاقة وظيفية متاحة بعد احتساب الطلبات المعتمدة الأخرى؛ راجع العدد المعتمد.")
            hired_count = RecruitmentCandidate.objects.filter(
                request=recruitment, stage=RecruitmentCandidate.Stage.HIRED,
            ).count()
            if hired_count >= recruitment.headcount:
                raise ValidationError("تم استكمال العدد المطلوب في طلب التوظيف.")
            employee = Employee.objects.create(
                company=recruitment.company,
                code=f"REC-{recruitment.company_id}-{candidate.pk}",
                full_name_ar=candidate.full_name,
                email=candidate.email,
                phone=candidate.phone,
                branch=recruitment.branch,
                department=recruitment.department or position.department,
                position=position,
                contract_type=offer.contract_type,
                hire_date=offer.proposed_start_date,
                contract_end_date=offer.contract_end_date,
                status=Employee.Status.ACTIVE,
                basic_salary=offer.salary,
                currency=offer.currency,
                created_by=request.user,
            )
            EmployeeSalaryHistory.objects.create(
                employee=employee,
                effective_date=offer.proposed_start_date,
                previous_salary=Decimal("0"),
                new_salary=offer.salary,
                change_type=EmployeeSalaryHistory.ChangeType.ADJUSTMENT,
                reason=f"الراتب الابتدائي من عرض التوظيف رقم {offer.pk}.",
                changed_by=request.user,
            )
            EmployeeContract.objects.create(
                employee=employee,
                reference=f"REC-OFFER-{offer.pk}",
                contract_type=offer.contract_type,
                start_date=offer.proposed_start_date,
                end_date=offer.contract_end_date,
                basic_salary_snapshot=offer.salary,
                currency=offer.currency,
                status=EmployeeContract.Status.ACTIVE,
                created_by=request.user,
                notes=f"تم إنشاؤه من عرض التوظيف رقم {offer.pk}.",
            )
            EmployeeEmploymentEvent.objects.create(
                employee=employee,
                event_type=EmployeeEmploymentEvent.EventType.HIRED,
                effective_date=offer.proposed_start_date,
                new_branch=recruitment.branch,
                new_department=employee.department,
                new_position=position,
                new_status=Employee.Status.ACTIVE,
                reason=f"تعيين بعد قبول العرض الوظيفي رقم {offer.pk}.",
                created_by=request.user,
            )
            candidate.employee = employee
            candidate.stage = RecruitmentCandidate.Stage.HIRED
            candidate.save(update_fields=("employee", "stage", "updated_at"))
        return response.Response({"offer": self.get_serializer(offer).data, "employee_id": employee.pk}, status=status.HTTP_201_CREATED)


class DepartmentViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = Department.objects.select_related("company", "branch", "parent").all()
    serializer_class = DepartmentSerializer
    filterset_fields = ("company", "branch", "parent", "is_active")
    search_fields = ("code", "name_ar")
    ordering_fields = ("code", "name_ar")

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            qs = qs.filter(Q(branch__isnull=True) | Q(branch__in=accessible_branches(self.request.user)))
        return qs

    def perform_create(self, serializer):
        company = serializer.validated_data["company"]
        branch = serializer.validated_data.get("branch")
        self.check_company_write(company.pk)
        if branch and not can_access_branch(self.request.user, branch.pk, company.pk):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الإدارة.")
        serializer.save()

    def perform_update(self, serializer):
        company = serializer.validated_data.get("company", serializer.instance.company)
        branch = serializer.validated_data.get("branch", serializer.instance.branch)
        self.check_company_write(company.pk)
        if branch and not can_access_branch(self.request.user, branch.pk, company.pk):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الإدارة.")
        serializer.save()


class JobGradeViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = JobGrade.objects.select_related("company").all()
    serializer_class = JobGradeSerializer
    filterset_fields = ("company", "is_active")
    search_fields = ("code", "name_ar")
    ordering_fields = ("code", "name_ar", "min_salary", "max_salary")


class JobPositionViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = JobPosition.objects.select_related("company", "department", "grade").all()
    serializer_class = JobPositionSerializer
    filterset_fields = ("company", "department", "is_active")
    search_fields = ("code", "name_ar")


class EmployeeSensitiveSearchFilter(SearchFilter):
    """Search ordinary employee fields plus exact HMAC matches for encrypted identifiers."""

    def filter_queryset(self, request, queryset, view):
        text_matches = super().filter_queryset(request, queryset, view)
        search = request.query_params.get(self.search_param, "").strip()
        if not search:
            return text_matches
        try:
            digest = sensitive_value_hash(search)
        except ImproperlyConfigured:
            return text_matches
        exact_matches = queryset.filter(
            Q(national_id_hash=digest)
            | Q(insurance_number_hash=digest)
            | Q(bank_account_hash=digest)
        )
        return (text_matches | exact_matches).distinct()


class EmployeeViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "payroll_officer", "attendance_officer", "hr_auditor", "viewer", "employee")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = Employee.objects.select_related("company", "branch", "department", "position", "currency", "manager__user").all()
    serializer_class = EmployeeSerializer
    filter_backends = (DjangoFilterBackend, EmployeeSensitiveSearchFilter, OrderingFilter)
    filterset_fields = ("company", "branch", "department", "position", "status", "contract_type")
    search_fields = ("code", "full_name_ar", "full_name_en", "phone")
    ordering_fields = ("code", "full_name_ar", "hire_date", "basic_salary")

    def get_queryset(self):
        """تجهيز السجلات المسموح بعرضها بعد تطبيق نطاق الشركة والفرع."""
        qs = super().get_queryset()
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            qs = qs.filter(branch__in=accessible_branches(self.request.user))
        sensitive_filters = (
            ("national_id", "national_id_hash"),
            ("insurance_number", "insurance_number_hash"),
            ("bank_account", "bank_account_hash"),
        )
        can_view_all = self.request.user.has_perm("hr.view_sensitive_employee_data")
        if not can_view_all:
            hr_manager_companies = CompanyMembership.objects.filter(
                user=self.request.user, is_active=True,
                role__in=("admin", "accountant", "hr_manager", "hr_officer", "payroll_officer", "attendance_officer", "hr_auditor"),
            ).values("company_id")
            qs = qs.filter(
                Q(user=self.request.user)
                | Q(manager__user=self.request.user)
                | Q(company_id__in=hr_manager_companies, branch__in=accessible_branches(self.request.user))
            )
        for parameter, hash_field in sensitive_filters:
            raw_value = self.request.query_params.get(parameter)
            if raw_value:
                qs = qs.filter(**{hash_field: sensitive_value_hash(raw_value)})
        return qs

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        company = serializer.validated_data["company"]
        branch = serializer.validated_data["branch"]
        self.check_company_write(company.pk)
        if not can_access_branch(self.request.user, branch.pk, company.pk):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        """حفظ التعديلات المسموح بها بعد إعادة فحص نطاق السجل."""
        company = serializer.validated_data.get("company", serializer.instance.company)
        branch = serializer.validated_data.get("branch", serializer.instance.branch)
        self.check_company_write(company.pk)
        if not can_access_branch(self.request.user, branch.pk, company.pk):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")
        serializer.save()

    @decorators.action(detail=True, methods=("post",), url_path="create-login")
    @transaction.atomic
    def create_login(self, request, pk=None):
        """Create and link a least-privilege employee login for this employee."""
        from django.contrib.auth import get_user_model
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        employee = Employee.objects.select_for_update().select_related("company", "branch").get(
            pk=self.get_object().pk
        )
        self.check_company_write(employee.company_id, roles=("admin", "hr_manager"))
        if employee.user_id:
            raise ValidationError("هذا الموظف مرتبط بالفعل بحساب دخول.")
        username = str(request.data.get("username", "")).strip()
        email = str(request.data.get("email", "")).strip()
        password = request.data.get("password", "")
        if not username or len(username) > 150:
            raise ValidationError({"username": "أدخل اسم مستخدم صالحًا لا يتجاوز 150 حرفًا."})
        if not isinstance(password, str) or not password:
            raise ValidationError({"password": "أدخل كلمة مرور أولية للموظف."})
        User = get_user_model()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username": "اسم المستخدم مستخدم بالفعل."})
        try:
            validate_password(password)
        except DjangoValidationError as exc:
            raise ValidationError({"password": list(exc.messages)}) from exc
        user = User.objects.create_user(
            username=username, password=password,
            display_name=employee.full_name_ar, email=email,
        )
        membership = CompanyMembership.objects.create(
            user=user, company=employee.company, role=CompanyMembership.Role.EMPLOYEE,
            all_branches=False, is_active=True,
        )
        membership.branches.add(employee.branch)
        employee.user = user
        employee.save(update_fields=("user", "updated_at"))
        return response.Response({
            "detail": "تم إنشاء حساب دخول وربطه بملف الموظف.",
            "username": user.get_username(),
            "employee_id": employee.pk,
            "membership_id": membership.pk,
        }, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        """حذف أو تعطيل السجل وفق قيود الارتباط والحالة المالية."""
        self.check_company_write(instance.company_id, roles=("admin",))
        related = (
            ("عناصر الأجر", instance.compensation_items.exists()),
            ("سجلات الحضور", instance.attendance.exists()),
            ("طلبات الإجازة", instance.leave_requests.exists()),
            ("السلف", instance.loans.exists()),
            ("تاريخ الرواتب", instance.salary_history.exists()),
            ("نتائج المرتبات", instance.payroll_results.exists()),
        )
        linked = [label for label, exists in related if exists]
        if linked:
            raise ValidationError({"employee": "لا يمكن حذف الموظف لوجود سجلات مرتبطة: " + "، ".join(linked) + ". أوقف الموظف بدلًا من حذفه."})
        instance.delete()


class PayrollComponentViewSet(CompanyScopedViewSet):
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    admin_roles = ("admin", "hr_manager")
    queryset = PayrollComponent.objects.select_related("company", "expense_account", "payable_account").all()
    serializer_class = PayrollComponentSerializer
    filterset_fields = ("company", "kind", "method", "is_active", "is_bonus")
    search_fields = ("code", "name_ar")


class EmployeeBonusRunViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    http_method_names = ("get", "post", "head", "options")
    queryset = EmployeeBonusRun.objects.select_related(
        "company", "component", "department", "payroll_cycle", "created_by", "approved_by",
    ).prefetch_related("lines__employee", "lines__employee__department").all()
    serializer_class = EmployeeBonusRunSerializer
    filterset_fields = ("company", "component", "status", "effective_date", "scope")

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            allowed_companies = CompanyMembership.objects.filter(
                user=self.request.user, is_active=True, all_branches=True,
                role__in=self.read_roles,
            ).values("company_id")
            qs = qs.filter(company_id__in=allowed_companies)
        return qs

    def check_company_write(self, company_id, roles=None):
        roles = roles or self.write_roles
        super().check_company_write(company_id, roles=roles)
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            allowed = CompanyMembership.objects.filter(
                user=self.request.user, company_id=company_id, is_active=True,
                all_branches=True, role__in=roles,
            ).exists()
            if not allowed:
                raise PermissionDenied("إدارة المكافآت تتطلب صلاحية على جميع فروع الشركة.")

    def perform_create(self, serializer):
        company = serializer.validated_data["company"]
        component = serializer.validated_data["component"]
        self.check_company_write(company.pk)
        if component.company_id != company.pk or not component.is_bonus or not component.is_active:
            raise ValidationError({"component": "اختر تعريف مكافأة نشطًا تابعًا لنفس الشركة."})
        number = f"BON-{timezone.localdate():%Y%m%d}-{uuid.uuid4().hex[:8].upper()}"
        serializer.save(created_by=self.request.user, number=number)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def calculate(self, request, pk=None):
        run = self.get_queryset().select_for_update(of=("self",)).get(pk=self.get_object().pk)
        self.check_company_write(run.company_id)
        if run.status not in (EmployeeBonusRun.Status.DRAFT, EmployeeBonusRun.Status.CALCULATED) or run.payroll_cycle_id:
            raise ValidationError("لا يمكن إعادة احتساب دفعة مكافآت معتمدة أو مرتبطة بدورة مرتبات.")
        component = run.component
        if not component.is_active or not component.is_bonus or component.kind != PayrollComponent.Kind.EARNING:
            raise ValidationError("تعريف المكافأة غير نشط أو غير صالح.")
        no_exit_date_before_effective = (
            (Q(termination_date__isnull=True) | Q(termination_date__gte=run.effective_date))
            & (Q(pension_date__isnull=True) | Q(pension_date__gte=run.effective_date))
        )
        active_on_effective_date = (
            Q(status__in=(Employee.Status.ACTIVE, Employee.Status.LEAVE, Employee.Status.UNPAID_LEAVE))
            & ~Q(employment_status__in=(Employee.EmploymentStatus.RESIGNED, Employee.EmploymentStatus.RETIRED))
            & no_exit_date_before_effective
        )
        resigned_on_effective_date = (
            (Q(status=Employee.Status.RESIGNED) | Q(employment_status=Employee.EmploymentStatus.RESIGNED))
            & Q(termination_date__gte=run.effective_date)
            & no_exit_date_before_effective
        )
        retired_on_effective_date = (
            (Q(status=Employee.Status.RETIRED) | Q(employment_status=Employee.EmploymentStatus.RETIRED))
            & (
                Q(pension_date__gte=run.effective_date)
                | Q(pension_date__isnull=True, termination_date__gte=run.effective_date)
            )
            & no_exit_date_before_effective
        )
        employees = Employee.objects.filter(
            company_id=run.company_id,
            hire_date__lte=run.effective_date,
        ).filter(
            active_on_effective_date | resigned_on_effective_date | retired_on_effective_date
        ).select_related("currency", "branch", "department").select_for_update(of=("self",)).order_by("code")
        if run.scope == EmployeeBonusRun.Scope.DEPARTMENT:
            employees = employees.filter(department_id=run.department_id)
        elif run.scope == EmployeeBonusRun.Scope.PERMANENT:
            employees = employees.filter(employment_status=Employee.EmploymentStatus.PERMANENT)
        elif run.scope == EmployeeBonusRun.Scope.COMPREHENSIVE_REWARD:
            employees = employees.filter(employment_status=Employee.EmploymentStatus.COMPREHENSIVE_REWARD)
        elif run.scope == EmployeeBonusRun.Scope.TEMPORARY:
            employees = employees.filter(contract_type=Employee.ContractType.TEMPORARY)
        elif run.scope == EmployeeBonusRun.Scope.SELECTED:
            employees = employees.filter(pk__in=run.employee_ids)
        if run.excluded_employee_ids:
            employees = employees.exclude(pk__in=run.excluded_employee_ids)
        selected = list(employees)
        if not selected:
            raise ValidationError("لا يوجد موظفون مستحقون للمكافأة في النطاق والتاريخ المحددين.")
        if run.scope == EmployeeBonusRun.Scope.SELECTED:
            requested_ids = set(run.employee_ids) - set(run.excluded_employee_ids)
            if {employee.pk for employee in selected} != requested_ids:
                raise ValidationError("بعض الموظفين المحددين لا تنطبق عليهم فترة الاستحقاق؛ راجع تاريخ التعيين أو انتهاء الخدمة.")
        for employee in selected:
            if not can_access_branch(request.user, employee.branch_id, run.company_id):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى أحد فروع الموظفين المستهدفين.")
            duplicate = EmployeeBonusLine.objects.filter(
                employee=employee,
                run__component=component,
                run__effective_date=run.effective_date,
                run__status__in=(
                    EmployeeBonusRun.Status.CALCULATED,
                    EmployeeBonusRun.Status.APPROVED,
                    EmployeeBonusRun.Status.INCLUDED,
                ),
            ).exclude(run=run).exists()
            if duplicate:
                raise ValidationError(f"المكافأة {component.name_ar} مسجلة بالفعل للموظف {employee.code} في نفس تاريخ الاستحقاق.")
        value = component.default_value
        daily_divisor = Decimal("30")
        if component.method == PayrollComponent.Method.PER_DAY:
            rule_set = PayrollRuleSet.objects.filter(
                company_id=run.company_id, country=run.company.country, is_active=True, effective_from__lte=run.effective_date,
            ).filter(
                Q(effective_to__isnull=True) | Q(effective_to__gte=run.effective_date)
            ).order_by("-effective_from").first()
            if rule_set and isinstance(rule_set.configuration, dict):
                try:
                    daily_divisor = Decimal(str(rule_set.configuration.get("monthly_daily_divisor", "30")))
                except Exception as exc:
                    raise ValidationError("مقسم اليومية في قواعد المرتبات غير صالح.") from exc
            if not daily_divisor.is_finite() or daily_divisor <= 0:
                raise ValidationError("مقسم اليومية يجب أن يكون أكبر من صفر.")
        run.lines.all().delete()
        for employee in selected:
            basic_salary = salary_for_date(employee, run.effective_date)
            if component.method == PayrollComponent.Method.FIXED:
                amount = money(value)
                basis = {"method": "fixed_per_employee", "value": str(value)}
            elif component.method == PayrollComponent.Method.PERCENT_BASIC:
                amount = money(basic_salary * value / Decimal("100"))
                basis = {"method": "percent_basic", "rate": str(value), "basic_salary": str(basic_salary)}
            elif component.method == PayrollComponent.Method.PER_DAY:
                amount = money(basic_salary / daily_divisor * value)
                basis = {"method": "per_day", "days": str(value), "basic_salary": str(basic_salary), "daily_divisor": str(daily_divisor)}
            else:
                raise ValidationError("طريقة حساب المكافأة يجب أن تكون مبلغًا ثابتًا أو نسبة من الأساسي أو عدد أيام.")
            if amount <= 0:
                raise ValidationError(f"قيمة المكافأة للموظف {employee.code} يجب أن تكون أكبر من صفر.")
            EmployeeBonusLine.objects.create(
                run=run, employee=employee, basic_salary_snapshot=basic_salary,
                amount=amount, currency_code_snapshot=employee.currency.code,
                calculation_snapshot=basis,
            )
        run.status = EmployeeBonusRun.Status.CALCULATED
        run.save(update_fields=("status", "updated_at"))
        return response.Response(self.get_serializer(run).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def approve(self, request, pk=None):
        run = self.get_object()
        self.check_company_write(run.company_id, roles=("admin", "hr_manager"))
        run = EmployeeBonusRun.objects.select_for_update().get(pk=run.pk)
        if run.status != EmployeeBonusRun.Status.CALCULATED or not run.lines.exists():
            raise ValidationError("يجب احتساب المكافأة ومراجعة المستفيدين قبل الاعتماد.")
        if not run.component.is_active:
            raise ValidationError("تعريف المكافأة موقوف؛ لا يمكن اعتماد هذه الدفعة.")
        run.status = EmployeeBonusRun.Status.APPROVED
        run.approved_by = request.user
        run.approved_at = timezone.now()
        run.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
        return response.Response(self.get_serializer(run).data)


class EmployeeComponentViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeComponent.objects.select_related("employee", "component", "employee__company").all()
    serializer_class = EmployeeComponentSerializer

    def perform_create(self, serializer):
        """حفظ تكليف عنصر المرتب دون تمرير حقول غير موجودة في الموديل."""
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        serializer.save()


class AttendanceViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "attendance_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "attendance_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = AttendanceRecord.objects.select_related("employee", "employee__company").all()
    serializer_class = AttendanceRecordSerializer
    filterset_fields = ("employee", "employee__company", "work_date", "status")
    ordering_fields = ("work_date", "worked_hours", "overtime_hours")

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        self.check_employee_write(serializer.validated_data["employee"])
        serializer.save(entered_by=self.request.user)


class LeaveRequestViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "attendance_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer", "attendance_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = LeaveRequest.objects.select_related("employee", "employee__company").all()
    serializer_class = LeaveRequestSerializer
    filterset_fields = ("employee", "employee__company", "kind", "status")

    def _check_no_overlapping_leave(self, employee, start_date, end_date, exclude_id=None):
        overlapping = LeaveRequest.objects.select_for_update(of=("self",)).filter(
            employee_id=employee.pk,
            status__in=(LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED),
            start_date__lte=end_date,
            end_date__gte=start_date,
        )
        if exclude_id:
            overlapping = overlapping.exclude(pk=exclude_id)
        if overlapping.exists():
            raise ValidationError("توجد إجازة أخرى معلقة أو معتمدة تتداخل مع هذه الفترة.")

    @transaction.atomic
    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        if employee.user_id == self.request.user.pk and has_company_role(self.request.user, employee.company_id, ("employee",)):
            if not can_access_branch(self.request.user, employee.branch_id, employee.company_id):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")
        else:
            self.check_employee_write(employee)
        employee = Employee.objects.select_for_update(of=("self",)).get(pk=employee.pk)
        self._check_no_overlapping_leave(
            employee, serializer.validated_data["start_date"],
            serializer.validated_data["end_date"],
        )
        serializer.save(created_by=self.request.user)

    @transaction.atomic
    def perform_update(self, serializer):
        leave = serializer.instance
        self.check_employee_write(leave.employee)
        if leave.status != LeaveRequest.Status.PENDING:
            raise ValidationError("لا يمكن تعديل طلب إجازة بعد اعتماده أو رفضه.")
        if serializer.validated_data.get("employee", leave.employee).pk != leave.employee_id:
            raise ValidationError("لا يمكن نقل طلب الإجازة إلى ملف موظف آخر.")
        employee = Employee.objects.select_for_update(of=("self",)).get(pk=leave.employee_id)
        self._check_no_overlapping_leave(
            employee, serializer.validated_data.get("start_date", leave.start_date),
            serializer.validated_data.get("end_date", leave.end_date), exclude_id=leave.pk,
        )
        serializer.save()

    @transaction.atomic
    def perform_destroy(self, instance):
        leave = LeaveRequest.objects.select_for_update(of=("self",)).select_related("employee").get(pk=instance.pk)
        self.check_employee_write(leave.employee, admin_only=True)
        if leave.status != LeaveRequest.Status.PENDING:
            raise ValidationError("لا يمكن حذف طلب إجازة تمت معالجته.")
        leave.delete()

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def approve(self, request, pk=None):
        """اعتماد طلب الإجازة مع منع الاعتماد الذاتي وتوثيق الاستثناء الأعلى."""
        leave = LeaveRequest.objects.select_for_update().select_related("employee", "employee__company").get(pk=self.get_object().pk)
        self.check_employee_write(leave.employee, admin_only=True)
        Employee.objects.select_for_update(of=("self",)).get(pk=leave.employee_id)
        if leave.status != LeaveRequest.Status.PENDING:
            raise ValidationError("لا يمكن اعتماد أو رفض طلب تمت معالجته.")
        if leave.created_by_id == request.user.pk or leave.employee.user_id == request.user.pk:
            raise PermissionDenied("ممنوع اعتماد طلب الإجازة ذاتيًا؛ يجب أن يكون المعتمد شخصًا آخر غير المنشئ والموظف صاحب الطلب.")
        overlapping = LeaveRequest.objects.select_for_update(of=("self",)).filter(
            employee_id=leave.employee_id,
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=leave.end_date,
            end_date__gte=leave.start_date,
        ).exclude(pk=leave.pk)
        if overlapping.exists():
            raise ValidationError("توجد إجازة أخرى معلقة أو معتمدة تتداخل مع هذه الفترة.")
        if leave.kind == LeaveRequest.Kind.ANNUAL:
            balance = EmployeeLeaveBalance.objects.select_for_update().filter(
                employee=leave.employee, kind=leave.kind, year=leave.start_date.year,
            ).first()
            if balance and balance.available_days < leave.days:
                raise ValidationError(
                    f"الرصيد السنوي غير كافٍ. المتاح {balance.available_days} يوم، والمطلوب {leave.days} يوم."
                )
        leave.status = LeaveRequest.Status.APPROVED
        leave.approved_by = request.user
        leave.approved_at = timezone.now()
        leave.save(update_fields=("status", "approved_by", "approved_at"))
        return response.Response(self.get_serializer(leave).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def reject(self, request, pk=None):
        """رفض طلب الإجازة مع منع تعارض المصالح وتوثيق الاستثناء الأعلى."""
        leave = LeaveRequest.objects.select_for_update().select_related("employee", "employee__company").get(pk=self.get_object().pk)
        self.check_employee_write(leave.employee, admin_only=True)
        if leave.status != LeaveRequest.Status.PENDING:
            raise ValidationError("لا يمكن رفض طلب تمت معالجته.")
        if leave.created_by_id == request.user.pk or leave.employee.user_id == request.user.pk:
            raise PermissionDenied("ممنوع اتخاذ قرار في طلب الإجازة ذاتيًا؛ يجب أن يكون صاحب القرار شخصًا آخر غير المنشئ والموظف صاحب الطلب.")
        leave.status = LeaveRequest.Status.REJECTED
        leave.approved_by = request.user
        leave.approved_at = timezone.now()
        leave.save(update_fields=("status", "approved_by", "approved_at"))
        return response.Response(self.get_serializer(leave).data)


class EmployeeDisciplinaryActionViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeDisciplinaryAction.objects.select_related(
        "employee", "employee__company", "created_by", "decided_by",
    ).all()
    serializer_class = EmployeeDisciplinaryActionSerializer
    filterset_fields = ("employee", "employee__company", "kind", "status", "incident_date")
    ordering_fields = ("incident_date", "created_at", "deduction_amount")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee, admin_only=True)
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        action = serializer.instance
        self.check_employee_write(action.employee, admin_only=True)
        if action.status != EmployeeDisciplinaryAction.Status.PENDING:
            raise ValidationError("لا يمكن تعديل جزاء بعد اتخاذ قرار بشأنه.")
        serializer.save()

    def perform_destroy(self, instance):
        self.check_employee_write(instance.employee, admin_only=True)
        if instance.status != EmployeeDisciplinaryAction.Status.PENDING:
            raise ValidationError("لا يمكن حذف جزاء معتمد أو مرفوض.")
        instance.delete()

    def _decide(self, request, approve):
        action = EmployeeDisciplinaryAction.objects.select_for_update().select_related(
            "employee", "employee__company",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(action.employee, admin_only=True)
        if action.status != EmployeeDisciplinaryAction.Status.PENDING:
            raise ValidationError("تم اتخاذ قرار بشأن هذا الجزاء بالفعل.")
        if action.created_by_id == request.user.pk or action.employee.user_id == request.user.pk:
            raise PermissionDenied("لا يجوز اعتماد أو رفض جزاء يخصك أو أنشأته بنفسك.")
        action.status = (
            EmployeeDisciplinaryAction.Status.APPROVED if approve
            else EmployeeDisciplinaryAction.Status.REJECTED
        )
        action.decided_by = request.user
        action.decided_at = timezone.now()
        action.save(update_fields=("status", "decided_by", "decided_at"))
        return response.Response(self.get_serializer(action).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def approve(self, request, pk=None):
        return self._decide(request, True)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def reject(self, request, pk=None):
        return self._decide(request, False)

class EmployeeLeaveBalanceViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "hr_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeLeaveBalance.objects.select_related("employee", "employee__company", "updated_by").all()
    serializer_class = EmployeeLeaveBalanceSerializer
    filterset_fields = ("employee", "employee__company", "kind", "year")
    ordering_fields = ("year", "kind", "updated_at")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee, admin_only=True)
        serializer.save(updated_by=self.request.user)

    def perform_update(self, serializer):
        employee = serializer.validated_data.get("employee", serializer.instance.employee)
        self.check_employee_write(employee, admin_only=True)
        serializer.save(updated_by=self.request.user)

    def perform_destroy(self, instance):
        self.check_employee_write(instance.employee, admin_only=True)
        if instance.used_days:
            raise ValidationError("لا يمكن حذف رصيد له إجازات معتمدة؛ استخدم تسوية رصيد موثقة.")
        instance.delete()


class EmployeeBusinessTripViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "hr_officer", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeBusinessTrip.objects.select_related(
        "employee", "employee__company", "employee__branch", "currency",
        "created_by", "decided_by", "settled_by",
    ).all()
    serializer_class = EmployeeBusinessTripSerializer
    filterset_fields = ("employee", "employee__company", "status", "currency")
    ordering_fields = ("start_date", "end_date", "created_at", "status")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        serializer.save(created_by=self.request.user, status=EmployeeBusinessTrip.Status.PENDING)

    def perform_update(self, serializer):
        trip = serializer.instance
        self.check_employee_write(trip.employee)
        if trip.status != EmployeeBusinessTrip.Status.PENDING:
            raise ValidationError("لا يمكن تعديل مأمورية بعد اعتمادها أو رفضها.")
        serializer.save()

    def perform_destroy(self, instance):
        self.check_employee_write(instance.employee, admin_only=True)
        if instance.status != EmployeeBusinessTrip.Status.PENDING:
            raise ValidationError("لا يمكن حذف مأمورية تمت معالجتها.")
        instance.delete()

    def _decide(self, request, approve):
        trip = EmployeeBusinessTrip.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(trip.employee, admin_only=True)
        if trip.status != EmployeeBusinessTrip.Status.PENDING:
            raise ValidationError("تم اتخاذ قرار بشأن هذه المأمورية بالفعل.")
        if trip.created_by_id == request.user.pk or trip.employee.user_id == request.user.pk:
            raise PermissionDenied("لا يجوز اعتماد أو رفض مأمورية أنشأتها أو تخصك.")
        trip.status = (
            EmployeeBusinessTrip.Status.APPROVED if approve
            else EmployeeBusinessTrip.Status.REJECTED
        )
        trip.decided_by = request.user
        trip.decided_at = timezone.now()
        trip.save(update_fields=("status", "decided_by", "decided_at", "updated_at"))
        return response.Response(self.get_serializer(trip).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def approve(self, request, pk=None):
        return self._decide(request, True)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def reject(self, request, pk=None):
        return self._decide(request, False)

    @decorators.action(detail=True, methods=("post",), url_path="prepare-advance")
    @transaction.atomic
    def prepare_advance(self, request, pk=None):
        trip = EmployeeBusinessTrip.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company", "employee__branch",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(trip.employee, admin_only=True)
        if trip.status != EmployeeBusinessTrip.Status.APPROVED:
            raise ValidationError("يجب اعتماد المأمورية قبل إعداد صرف السلفة.")
        if trip.advance_amount <= 0:
            raise ValidationError({"advance_amount": "لا توجد سلفة مطلوبة لهذه المأمورية."})
        if trip.advance_transaction_id:
            raise ValidationError("تم إعداد مستند صرف السلفة لهذه المأمورية بالفعل.")
        try:
            treasury_account_id = int(request.data.get("treasury_account_id"))
            receivable_account_id = int(request.data.get("receivable_account_id"))
        except (TypeError, ValueError):
            raise ValidationError("حدد حساب الخزينة وحساب عهدة/سلف المأموريات.") from None
        treasury_account = TreasuryAccount.objects.select_for_update(of=("self",)).select_related(
            "company__base_currency", "branch", "account",
        ).filter(pk=treasury_account_id, company_id=trip.employee.company_id).first()
        if not treasury_account or not treasury_account.is_active:
            raise ValidationError({"treasury_account_id": "حساب الخزينة غير موجود أو غير نشط."})
        if treasury_account.currency_code != trip.employee.company.base_currency.code:
            raise ValidationError({"treasury_account_id": "يجب اختيار خزينة بالعملة الأساسية للشركة لصرف السلفة."})
        if treasury_account.branch_id and treasury_account.branch_id != trip.employee.branch_id:
            raise ValidationError({"treasury_account_id": "حساب الخزينة لا يتبع فرع الموظف."})
        if not can_access_branch(request.user, trip.employee.branch_id, trip.employee.company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")
        from accounting.models import ChartOfAccount
        receivable = ChartOfAccount.objects.select_for_update(of=("self",)).filter(
            pk=receivable_account_id, company_id=trip.employee.company_id,
            is_active=True, is_group=False, allow_posting=True, nature=ChartOfAccount.Nature.ASSET,
        ).first()
        if not receivable:
            raise ValidationError({"receivable_account_id": "اختر حساب عهدة تفصيليًا ونشطًا من الأصول وقابلًا للترحيل."})
        if receivable.pk == treasury_account.account_id:
            raise ValidationError({"receivable_account_id": "حساب العهدة يجب أن يكون مستقلًا عن حساب الخزينة."})
        transaction_date = parse_date(str(request.data.get("transaction_date", ""))) if request.data.get("transaction_date") else timezone.localdate()
        if not transaction_date:
            raise ValidationError({"transaction_date": "تاريخ الصرف غير صحيح."})
        fiscal_year = FiscalYear.objects.filter(
            company_id=trip.employee.company_id,
            start_date__lte=transaction_date, end_date__gte=transaction_date,
            status=FiscalYear.Status.OPEN,
        ).first()
        if not fiscal_year:
            raise ValidationError({"transaction_date": "لا توجد سنة مالية مفتوحة تغطي تاريخ صرف السلفة."})
        amount = (trip.advance_amount * trip.exchange_rate).quantize(Decimal("0.0001"))
        document = TreasuryTransaction(
            company=trip.employee.company,
            branch=trip.employee.branch,
            fiscal_year=fiscal_year,
            source_account=treasury_account,
            counter_account=receivable,
            kind=TreasuryTransaction.Kind.PAYMENT,
            status=TreasuryTransaction.Status.DRAFT,
            document_number=f"TRIPADV-{trip.pk}",
            transaction_date=transaction_date,
            amount=amount,
            description=f"سلفة مأمورية عمل للموظف {trip.employee.full_name_ar}"[:500],
            reference=f"HR-TRIP-{trip.pk}",
            cash_flow_category=TreasuryTransaction.CashFlowCategory.OPERATING,
            created_by=request.user,
        )
        try:
            document.full_clean()
            document.save()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc
        refresh_financial_approval(FinancialApprovalRequest.DocumentType.TREASURY_PAYMENT, document, request.user)
        trip.advance_receivable_account = receivable
        trip.advance_transaction = document
        trip.save(update_fields=("advance_receivable_account", "advance_transaction", "updated_at"))
        return response.Response(self.get_serializer(trip).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=("post",), url_path="post-advance")
    @transaction.atomic
    def post_advance(self, request, pk=None):
        trip = EmployeeBusinessTrip.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company", "employee__branch", "advance_transaction",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(trip.employee)
        if not has_company_role(request.user, trip.employee.company_id, ("admin", "accountant")):
            raise PermissionDenied("ترحيل سلفة المأمورية متاح للمحاسب أو مدير الشركة فقط.")
        if trip.status != EmployeeBusinessTrip.Status.APPROVED or not trip.advance_transaction_id:
            raise ValidationError("اعتمد المأمورية وجهّز مستند صرف السلفة أولًا.")
        document = TreasuryTransaction.objects.select_for_update(of=("self",)).get(pk=trip.advance_transaction_id)
        if document.status == TreasuryTransaction.Status.POSTED:
            raise ValidationError("تم ترحيل وصرف سلفة هذه المأمورية بالفعل.")
        if document.status != TreasuryTransaction.Status.DRAFT:
            raise ValidationError("مستند صرف السلفة ليس في حالة مسودة.")
        try:
            post_treasury_transaction(document.pk, request.user)
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc
        trip.refresh_from_db()
        return response.Response(self.get_serializer(trip).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def settle(self, request, pk=None):
        trip = EmployeeBusinessTrip.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company", "employee__branch",
            "advance_transaction", "advance_transaction__source_account",
            "advance_receivable_account",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(trip.employee)
        if not has_company_role(request.user, trip.employee.company_id, ("admin", "accountant")):
            raise PermissionDenied("التسوية المالية للمأمورية متاحة للمحاسب أو مدير الشركة فقط.")
        if trip.status != EmployeeBusinessTrip.Status.APPROVED:
            raise ValidationError("لا يمكن تسوية مأمورية غير معتمدة.")
        if trip.advance_amount > 0 and (
            not trip.advance_transaction_id
            or trip.advance_transaction.status != TreasuryTransaction.Status.POSTED
            or not trip.advance_receivable_account_id
        ):
            raise ValidationError("يجب صرف السلفة وترحيل سندها من الخزينة قبل تسوية المأمورية.")
        try:
            actual_expenses = Decimal(str(request.data.get("actual_expenses")))
        except Exception as exc:
            raise ValidationError({"actual_expenses": "أدخل إجمالي المصروفات الفعلية."}) from exc
        if not actual_expenses.is_finite() or actual_expenses < 0:
            raise ValidationError({"actual_expenses": "المصروف الفعلي يجب أن يكون رقمًا غير سالب."})
        settlement_date = parse_date(str(request.data.get("settlement_date", "")))
        if not settlement_date:
            raise ValidationError({"settlement_date": "تاريخ التسوية مطلوب بصيغة YYYY-MM-DD."})
        if settlement_date < trip.end_date:
            raise ValidationError({"settlement_date": "لا يمكن تسوية المأمورية قبل تاريخ انتهائها."})
        fiscal_year = FiscalYear.objects.filter(
            company_id=trip.employee.company_id,
            start_date__lte=settlement_date, end_date__gte=settlement_date,
            status=FiscalYear.Status.OPEN,
        ).first()
        if not fiscal_year:
            raise ValidationError({"settlement_date": "لا توجد سنة مالية مفتوحة تغطي تاريخ التسوية."})

        from accounting.models import ChartOfAccount, JournalEntry, JournalLine
        from accounting.services import post_journal

        actual_base = (actual_expenses * trip.exchange_rate).quantize(Decimal("0.0001"))
        advance_base = trip.advance_amount_base.quantize(Decimal("0.0001"))
        refund_amount = max(Decimal("0"), advance_base - actual_base)
        extra_due = max(Decimal("0"), actual_base - advance_base)

        expense_account = None
        if actual_base > 0:
            try:
                expense_account_id = int(request.data.get("expense_account_id"))
            except (TypeError, ValueError):
                raise ValidationError({"expense_account_id": "اختر حساب مصروفات المأموريات."}) from None
            expense_account = ChartOfAccount.objects.select_for_update(of=("self",)).filter(
                pk=expense_account_id, company_id=trip.employee.company_id,
                nature=ChartOfAccount.Nature.EXPENSE, is_active=True,
                is_group=False, allow_posting=True,
            ).first()
            if not expense_account:
                raise ValidationError({"expense_account_id": "اختر حساب مصروفات نشطًا وتفصيليًا وقابلًا للترحيل."})

        payable_account = None
        if extra_due > 0:
            try:
                payable_account_id = int(request.data.get("payable_account_id"))
            except (TypeError, ValueError):
                raise ValidationError({"payable_account_id": "اختر حساب مستحقات الموظفين."}) from None
            payable_account = ChartOfAccount.objects.select_for_update(of=("self",)).filter(
                pk=payable_account_id, company_id=trip.employee.company_id,
                nature=ChartOfAccount.Nature.LIABILITY, is_active=True,
                is_group=False, allow_posting=True,
            ).first()
            if not payable_account:
                raise ValidationError({"payable_account_id": "اختر حساب التزامات نشطًا وتفصيليًا وقابلًا للترحيل."})

        cash_transaction = None
        if refund_amount > 0 or extra_due > 0:
            treasury_account = None
            requested_treasury_id = request.data.get("settlement_treasury_account_id")
            if requested_treasury_id:
                try:
                    requested_treasury_id = int(requested_treasury_id)
                except (TypeError, ValueError):
                    raise ValidationError({"settlement_treasury_account_id": "حساب الخزينة المحدد غير صالح."}) from None
                treasury_account = TreasuryAccount.objects.select_for_update(of=("self",)).select_related(
                    "account", "company__base_currency", "branch",
                ).filter(pk=requested_treasury_id, company_id=trip.employee.company_id).first()
            elif trip.advance_transaction_id:
                treasury_account = trip.advance_transaction.source_account
            if not treasury_account or not treasury_account.is_active:
                raise ValidationError({"settlement_treasury_account_id": "حدد خزينة نشطة لتنفيذ رد المتبقي أو صرف الزيادة."})
            if treasury_account.currency_code != trip.employee.company.base_currency.code:
                raise ValidationError({"settlement_treasury_account_id": "يجب أن تكون خزينة التسوية بالعملة الأساسية للشركة."})
            if treasury_account.branch_id and treasury_account.branch_id != trip.employee.branch_id:
                raise ValidationError({"settlement_treasury_account_id": "خزينة التسوية لا تتبع فرع الموظف."})
            if refund_amount > 0 and trip.advance_receivable_account_id == treasury_account.account_id:
                raise ValidationError({"settlement_treasury_account_id": "خزينة رد السلفة يجب أن تختلف عن حساب عهدة الموظف."})
            if not can_access_branch(request.user, trip.employee.branch_id, trip.employee.company_id):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")

        journal_entry = None
        if actual_base > 0:
            entry = JournalEntry.objects.create(
                company=trip.employee.company,
                branch=trip.employee.branch,
                fiscal_year=fiscal_year,
                entry_number=f"TRIPSET-{trip.pk}",
                entry_date=settlement_date,
                description=f"تسوية مصروفات مأمورية الموظف {trip.employee.full_name_ar}"[:500],
                source_type=JournalEntry.Source.MANUAL,
                created_by=request.user,
            )
            JournalLine.objects.create(
                entry=entry, account=expense_account, debit=actual_base, credit=0,
                description=f"مصروفات مأمورية {trip.destination}"[:300],
                cost_center=trip.employee.cost_center,
            )
            advance_applied = min(actual_base, advance_base)
            if advance_applied > 0:
                JournalLine.objects.create(
                    entry=entry, account=trip.advance_receivable_account,
                    debit=0, credit=advance_applied,
                    description=f"تسوية عهدة مأمورية {trip.destination}"[:300],
                    cost_center=trip.employee.cost_center,
                )
            if extra_due > 0:
                JournalLine.objects.create(
                    entry=entry, account=payable_account, debit=0, credit=extra_due,
                    description=f"مستحقات موظف عن مأمورية {trip.destination}"[:300],
                    cost_center=trip.employee.cost_center,
                )
            try:
                journal_entry = post_journal(entry.pk, actor=request.user)
            except DjangoValidationError as exc:
                raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc

        if refund_amount > 0 or extra_due > 0:
            is_refund = refund_amount > 0
            cash_amount = refund_amount if is_refund else extra_due
            counter_account = trip.advance_receivable_account if is_refund else payable_account
            cash_transaction = TreasuryTransaction(
                company=trip.employee.company,
                branch=trip.employee.branch,
                fiscal_year=fiscal_year,
                source_account=treasury_account,
                counter_account=counter_account,
                kind=TreasuryTransaction.Kind.RECEIPT if is_refund else TreasuryTransaction.Kind.PAYMENT,
                status=TreasuryTransaction.Status.DRAFT,
                document_number=f"TRIPSETCASH-{trip.pk}",
                transaction_date=settlement_date,
                amount=cash_amount,
                description=(
                    f"رد متبقي سلفة مأمورية {trip.employee.full_name_ar}"
                    if is_refund else f"صرف مستحقات مأمورية {trip.employee.full_name_ar}"
                )[:500],
                reference=f"HR-TRIP-SET-{trip.pk}",
                cash_flow_category=TreasuryTransaction.CashFlowCategory.OPERATING,
                created_by=request.user,
            )
            try:
                cash_transaction.full_clean()
                cash_transaction.save()
            except DjangoValidationError as exc:
                raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc
            if not is_refund:
                refresh_financial_approval(
                    FinancialApprovalRequest.DocumentType.TREASURY_PAYMENT,
                    cash_transaction, request.user,
                )

        trip.actual_expenses = actual_expenses
        trip.settlement_date = settlement_date
        trip.settlement_note = str(request.data.get("settlement_note", "")).strip()
        trip.settlement_expense_account = expense_account
        trip.settlement_payable_account = payable_account
        trip.settlement_journal_entry = journal_entry
        trip.settlement_cash_transaction = cash_transaction
        trip.settled_by = request.user
        trip.status = EmployeeBusinessTrip.Status.SETTLED
        trip.save(update_fields=(
            "actual_expenses", "settlement_date", "settlement_note",
            "settlement_expense_account", "settlement_payable_account",
            "settlement_journal_entry", "settlement_cash_transaction",
            "settled_by", "status", "updated_at",
        ))
        return response.Response(self.get_serializer(trip).data)

    @decorators.action(detail=True, methods=("post",), url_path="post-settlement-cash")
    @transaction.atomic
    def post_settlement_cash(self, request, pk=None):
        trip = EmployeeBusinessTrip.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company", "employee__branch",
            "settlement_cash_transaction",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(trip.employee)
        if not has_company_role(request.user, trip.employee.company_id, ("admin", "accountant")):
            raise PermissionDenied("ترحيل سند تسوية المأمورية متاح للمحاسب أو مدير الشركة فقط.")
        if trip.status != EmployeeBusinessTrip.Status.SETTLED or not trip.settlement_cash_transaction_id:
            raise ValidationError("لا يوجد سند نقدي مرتبط بتسوية هذه المأمورية.")
        document = TreasuryTransaction.objects.select_for_update(of=("self",)).get(
            pk=trip.settlement_cash_transaction_id,
        )
        if document.status == TreasuryTransaction.Status.POSTED:
            raise ValidationError("تم ترحيل سند التسوية النقدي بالفعل.")
        if document.status != TreasuryTransaction.Status.DRAFT:
            raise ValidationError("سند التسوية النقدي ليس في حالة مسودة.")
        try:
            post_treasury_transaction(document.pk, request.user)
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc
        trip.refresh_from_db()
        return response.Response(self.get_serializer(trip).data)



class EmployeeLoanViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeLoan.objects.select_related("employee", "employee__company").all()
    serializer_class = EmployeeLoanSerializer
    filterset_fields = ("employee", "employee__company", "status")
    http_method_names = ("get", "post", "head", "options")

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        serializer.save(outstanding_balance=serializer.validated_data["principal"], status=EmployeeLoan.Status.DRAFT)

    @decorators.action(detail=False, methods=("post",), url_path="create-with-schedule")
    def create_with_schedule(self, request):
        """تنفيذ وظيفة create_with_schedule ضمن واجهات api.py مع احترام دورة المستند والصلاحيات المحاسبية."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        schedule = request.data.get("installments")
        if not isinstance(schedule, list) or len(schedule) != serializer.validated_data["installment_count"]:
            raise ValidationError({"installments": "عدد الأقساط في الجدول يجب أن يطابق عدد الأقساط في السلفة."})
        amounts = []
        normalized = []
        from django.utils.dateparse import parse_date
        previous_due_date = None
        for row in schedule:
            due_date = parse_date(str(row.get("due_date", "")))
            amount = Decimal(str(row.get("amount", "0")))
            if not due_date or amount <= 0:
                raise ValidationError({"installments": "كل قسط يحتاج تاريخ استحقاق وقيمة موجبة."})
            if due_date < serializer.validated_data["issue_date"] or (previous_due_date and due_date <= previous_due_date):
                raise ValidationError({"installments": "تواريخ الأقساط يجب أن تكون بعد تاريخ السلفة ومرتبة تصاعديًا."})
            amounts.append(amount)
            normalized.append((due_date, amount))
            previous_due_date = due_date
        principal = serializer.validated_data["principal"]
        if abs(sum(amounts, Decimal("0")) - principal) > Decimal("0.0001"):
            raise ValidationError({"installments": "مجموع الأقساط يجب أن يساوي أصل السلفة."})
        with transaction.atomic():
            loan = serializer.save(outstanding_balance=principal, status=EmployeeLoan.Status.DRAFT)
            LoanInstallment.objects.bulk_create([
                LoanInstallment(loan=loan, due_date=due_date, amount=amount)
                for due_date, amount in normalized
            ])
        return response.Response(self.get_serializer(loan).data, status=status.HTTP_201_CREATED)

    @decorators.action(detail=True, methods=("post",), url_path="disburse")
    @transaction.atomic
    def disburse(self, request, pk=None):
        """إعداد صرف السلفة من الخزينة وترحيله بعد استيفاء الاعتماد المالي."""
        loan = EmployeeLoan.objects.select_for_update(of=("self",)).select_related(
            "employee__company__base_currency", "employee__branch", "receivable_account",
            "disbursement_transaction",
        ).get(pk=self.get_object().pk)
        employee = loan.employee
        self.check_employee_write(employee)
        if not has_company_role(request.user, employee.company_id, ("admin", "accountant")):
            raise PermissionDenied("صرف السلفة متاح للمحاسب أو مدير الشركة فقط.")

        if loan.status in (EmployeeLoan.Status.SETTLED, EmployeeLoan.Status.SUSPENDED):
            raise ValidationError("لا يمكن صرف سلفة مسددة أو موقوفة.")
        if loan.disbursement_transaction_id:
            treasury_doc = TreasuryTransaction.objects.select_for_update(of=("self",)).select_related(
                "source_account", "counter_account", "fiscal_year",
            ).get(pk=loan.disbursement_transaction_id)
            if treasury_doc.status == TreasuryTransaction.Status.POSTED:
                if loan.status != EmployeeLoan.Status.ACTIVE:
                    loan.status = EmployeeLoan.Status.ACTIVE
                    loan.disbursed_at = loan.disbursed_at or timezone.now()
                    loan.disbursed_by = loan.disbursed_by or request.user
                    loan.save(update_fields=("status", "disbursed_at", "disbursed_by"))
                return response.Response(self.get_serializer(loan).data)
            if treasury_doc.status != TreasuryTransaction.Status.DRAFT:
                raise ValidationError("مستند صرف السلفة ملغي؛ راجع السلفة وأنشئ إجراء تصحيح معتمد.")
        else:
            if loan.status != EmployeeLoan.Status.DRAFT:
                raise ValidationError("السلفة الحالية لا تحتوي على مستند صرف؛ لا يمكن إنشاء صرف مكرر تلقائيًا.")
            if not loan.receivable_account_id:
                raise ValidationError({"receivable_account": "حدد حساب ذمم سلف الموظفين قبل الصرف."})
            if (
                loan.receivable_account.company_id != employee.company_id
                or loan.receivable_account.nature != "asset"
                or loan.receivable_account.is_group
                or not loan.receivable_account.allow_posting
                or not loan.receivable_account.is_active
            ):
                raise ValidationError({"receivable_account": "حساب ذمم السلف يجب أن يكون أصلًا تفصيليًا نشطًا قابلًا للترحيل."})
            treasury_account_id = request.data.get("treasury_account")
            if not treasury_account_id:
                raise ValidationError({"treasury_account": "اختر الخزينة أو البنك الذي سيتم صرف السلفة منه."})
            try:
                treasury_account = TreasuryAccount.objects.select_for_update(of=("self",)).select_related(
                    "account", "company__base_currency",
                ).get(pk=treasury_account_id, company_id=employee.company_id)
            except (TreasuryAccount.DoesNotExist, TypeError, ValueError):
                raise ValidationError({"treasury_account": "حساب الخزينة غير موجود ضمن الشركة."}) from None
            if not treasury_account.is_active or treasury_account.account.nature != "asset":
                raise ValidationError({"treasury_account": "اختر حساب خزينة نشطًا مرتبطًا بحساب أصول."})
            if treasury_account.branch_id and treasury_account.branch_id != employee.branch_id:
                raise ValidationError({"treasury_account": "فرع الخزينة لا يطابق فرع الموظف."})
            if treasury_account.currency_code != employee.company.base_currency.code or employee.currency_id != employee.company.base_currency_id:
                raise ValidationError({"treasury_account": "صرف السلف متاح حاليًا بالعملة الأساسية للشركة فقط؛ لا تستخدم حساب خزينة أجنبي."})
            if treasury_account.account_id == loan.receivable_account_id:
                raise ValidationError({"receivable_account": "حساب ذمم السلف يجب أن يختلف عن حساب الخزينة."})
            fiscal_year = FiscalYear.objects.filter(
                company_id=employee.company_id, status=FiscalYear.Status.OPEN,
                start_date__lte=loan.issue_date, end_date__gte=loan.issue_date,
            ).first()
            if not fiscal_year:
                raise ValidationError("لا توجد سنة مالية مفتوحة تغطي تاريخ السلفة.")
            treasury_doc = TreasuryTransaction.objects.create(
                company=employee.company, branch=employee.branch, fiscal_year=fiscal_year,
                source_account=treasury_account, counter_account=loan.receivable_account,
                kind=TreasuryTransaction.Kind.PAYMENT,
                document_number=f"LOAN-{loan.pk}",
                transaction_date=loan.issue_date, amount=loan.principal,
                description=f"صرف سلفة الموظف {employee.full_name_ar} رقم {loan.reference}"[:500],
                cash_flow_category=TreasuryTransaction.CashFlowCategory.FINANCING,
                created_by=request.user,
            )
            loan.disbursement_transaction = treasury_doc
            loan.status = EmployeeLoan.Status.PENDING
            loan.save(update_fields=("disbursement_transaction", "status"))
            refresh_financial_approval(
                FinancialApprovalRequest.DocumentType.TREASURY_PAYMENT,
                treasury_doc, request.user,
            )

        try:
            post_treasury_transaction(treasury_doc.pk, request.user)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            if getattr(exc, "code", None) == "approval_required":
                return response.Response({
                    **self.get_serializer(loan).data,
                    "approval_pending": True,
                    "detail": "تم تجهيز مستند صرف السلفة؛ يلزم اعتماد حد الصرف المالي قبل إعادة تنفيذ الصرف.",
                }, status=status.HTTP_202_ACCEPTED)
            raise ValidationError(detail) from exc

        loan.status = EmployeeLoan.Status.ACTIVE
        loan.disbursed_at = timezone.now()
        loan.disbursed_by = request.user
        loan.save(update_fields=("status", "disbursed_at", "disbursed_by"))
        return response.Response(self.get_serializer(loan).data, status=status.HTTP_200_OK)


class EmployeeSalaryHistoryViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeSalaryHistory.objects.select_related("employee", "employee__company", "changed_by").all()
    serializer_class = EmployeeSalaryHistorySerializer
    filterset_fields = ("employee", "employee__company", "change_type", "effective_date")
    http_method_names = ("get", "post", "head", "options")

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        from datetime import timedelta
        from django.db import transaction
        from .services import salary_for_date
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        effective_date = serializer.validated_data["effective_date"]
        with transaction.atomic():
            locked = Employee.objects.select_for_update().get(pk=employee.pk)
            if EmployeeSalaryHistory.objects.filter(employee=locked, effective_date=effective_date).exists():
                raise ValidationError({"effective_date": "يوجد تغيير راتب مسجل بالفعل في هذا التاريخ."})
            previous = salary_for_date(locked, effective_date - timedelta(days=1))
            serializer.save(previous_salary=previous, changed_by=self.request.user)
            if effective_date <= timezone.localdate():
                locked.basic_salary = salary_for_date(locked, timezone.localdate())
                locked._salary_history_update = True
                try:
                    locked.save(update_fields=("basic_salary", "updated_at"))
                finally:
                    del locked._salary_history_update


class PayrollRuleSetViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = PayrollRuleSet.objects.select_related("company").all()
    serializer_class = PayrollRuleSetSerializer
    filterset_fields = ("company", "country", "is_active")

    @transaction.atomic
    def perform_create(self, serializer):
        """إغلاق إصدار القواعد السابق وإنشاء إصدار جديد مع حماية الدورات التاريخية."""
        company = serializer.validated_data["company"]
        self.check_company_write(company.pk)
        country = serializer.validated_data["country"]
        effective_from = serializer.validated_data["effective_from"]
        previous = PayrollRuleSet.objects.select_for_update().filter(
            company=company, country=country, is_active=True,
            effective_to__isnull=True, effective_from__lt=effective_from,
        ).order_by("-effective_from").first()
        if previous:
            previous.effective_to = effective_from - timedelta(days=1)
            previous.save(update_fields=("effective_to",))
        serializer.save()


class PayrollCycleViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin",)
    queryset = PayrollCycle.objects.select_related("company", "rule_set", "journal_entry").prefetch_related("results").all()
    serializer_class = PayrollCycleSerializer
    filterset_fields = ("company", "status", "period_start", "period_end")
    ordering_fields = ("period_start", "payment_date", "status")

    def get_queryset(self):
        """تجهيز السجلات المسموح بعرضها بعد تطبيق نطاق الشركة والفرع."""
        qs = super().get_queryset()
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            from companies.models import CompanyMembership
            company_ids = CompanyMembership.objects.filter(
                user=self.request.user, is_active=True, all_branches=True,
                role__in=self.read_roles,
            ).values("company_id")
            qs = qs.filter(company_id__in=company_ids)
        return qs

    def check_company_write(self, company_id, roles=None):
        """التحقق من دور المستخدم قبل تعديل بيانات الشركة أو المرتبات."""
        roles = roles or self.write_roles
        super().check_company_write(company_id, roles=roles)
        if not self.request.user.is_superuser or is_platform_owner(self.request.user):
            from companies.models import CompanyMembership
            allowed = CompanyMembership.objects.filter(
                user=self.request.user, company_id=company_id, is_active=True,
                all_branches=True, role__in=roles,
            ).exists()
            if not allowed:
                raise PermissionDenied("إدارة دورة المرتبات تتطلب صلاحية على جميع فروع الشركة.")

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        self.check_company_write(serializer.validated_data["company"].pk)
        serializer.save(created_by=self.request.user)

    @decorators.action(detail=True, methods=("post",))
    def calculate(self, request, pk=None):
        """تشغيل احتساب دورة المرتبات وفق الإعدادات المعتمدة."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id)
        try:
            result = calculate_payroll_cycle(cycle.pk, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        return response.Response(result)

    @decorators.action(detail=True, methods=("post",))
    def send_to_review(self, request, pk=None):
        """إرسال دورة المرتبات للمراجعة قبل اعتمادها."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id)
        if cycle.status != PayrollCycle.Status.CALCULATED:
            raise ValidationError("يجب احتساب الدورة أولًا قبل إرسالها للمراجعة.")
        cycle.status = PayrollCycle.Status.REVIEW
        cycle.reviewed_by = request.user
        cycle.reviewed_at = timezone.now()
        cycle.save(update_fields=("status", "reviewed_by", "reviewed_at", "updated_at"))
        return response.Response(self.get_serializer(cycle).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def approve(self, request, pk=None):
        """اعتماد دورة المرتبات مع قفل السجل ومنع الاعتماد الذاتي."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id, roles=("admin", "hr_manager"))
        cycle = PayrollCycle.objects.select_for_update().get(pk=cycle.pk)
        if cycle.status != PayrollCycle.Status.REVIEW:
            raise ValidationError("الدورة يجب أن تكون تحت المراجعة قبل الاعتماد.")
        if cycle.created_by_id == request.user.pk:
            raise PermissionDenied("ممنوع اعتماد دورة المرتبات بواسطة منشئها؛ يجب أن يعتمدها مستخدم آخر مخوّل.")
        cycle.status = PayrollCycle.Status.APPROVED
        cycle.approved_by = request.user
        cycle.approved_at = timezone.now()
        cycle.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
        return response.Response(self.get_serializer(cycle).data)

    @decorators.action(detail=False, methods=("get",), url_path="my-payslips")
    def my_payslips(self, request):
        """إرجاع مفردات الرواتب المنشورة للموظف صاحب الحساب فقط."""
        try:
            company_id = int(request.query_params.get("company", ""))
        except (TypeError, ValueError):
            raise ValidationError({"company": "حدد الشركة المطلوبة."}) from None
        if not CompanyMembership.objects.filter(
            user=request.user, company_id=company_id, is_active=True,
            role=CompanyMembership.Role.EMPLOYEE,
        ).exists():
            raise PermissionDenied("مفردات الراتب متاحة لحساب الموظف المرتبط بالشركة فقط.")
        employee = Employee.objects.filter(company_id=company_id, user=request.user).select_related(
            "branch", "department", "currency",
        ).first()
        if not employee:
            return response.Response([])
        if not can_access_branch(request.user, employee.branch_id, company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع ملفك الوظيفي.")
        rows = PayrollResult.objects.filter(
            employee=employee,
            cycle__status__in=(
                PayrollCycle.Status.POSTED,
                PayrollCycle.Status.PAYMENT_PENDING,
                PayrollCycle.Status.PAID,
            ),
        ).select_related("cycle").prefetch_related("lines").order_by(
            "-cycle__period_start", "-pk",
        )[:24]
        serialized = PayrollResultSerializer(rows, many=True).data
        return response.Response([
            {
                **row,
                "period_start": result.cycle.period_start,
                "period_end": result.cycle.period_end,
                "payment_date": result.cycle.payment_date,
                "cycle_status": result.cycle.status,
            }
            for row, result in zip(serialized, rows, strict=True)
        ])

    @decorators.action(detail=True, methods=("get",))
    def results(self, request, pk=None):
        """عرض نتائج احتساب المرتبات وتفاصيل الموظفين."""
        cycle = self.get_object()
        rows = cycle.results.select_related("employee").prefetch_related("lines")
        return response.Response(PayrollResultSerializer(rows, many=True).data)

    @decorators.action(detail=True, methods=("post",))
    def post(self, request, pk=None):
        """ترحيل المستند أو تنفيذ إجراء الترحيل المرتبط به."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id, roles=("admin", "accountant"))
        try:
            result = post_payroll_cycle(cycle.pk, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        return response.Response(result)

    @decorators.action(detail=True, methods=("post",))
    def prepare_payment(self, request, pk=None):
        """إعداد عملية صرف المرتبات وربط حساب الخزينة."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id, roles=("admin", "accountant"))
        treasury_account_id = request.data.get("treasury_account_id")
        if not treasury_account_id:
            raise ValidationError({"treasury_account_id": "اختر حساب الخزينة أو البنك للصرف."})
        try:
            result = prepare_payroll_payment(cycle.pk, treasury_account_id, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        return response.Response(result)

    @decorators.action(detail=True, methods=("post",))
    def complete_payment(self, request, pk=None):
        """إتمام صرف المرتبات وتحديث حالة السداد."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id, roles=("admin", "accountant"))
        try:
            result = complete_payroll_payment(cycle.pk, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        return response.Response(result)


    @decorators.action(detail=True, methods=("post",))
    def cancel_payment_preparation(self, request, pk=None):
        """إلغاء إعداد الصرف المسودة وإعادة الدورة إلى حالة مستحقات مرحلة."""
        cycle = self.get_object()
        self.check_company_write(cycle.company_id, roles=("admin", "accountant"))
        try:
            result = cancel_payroll_payment_preparation(cycle.pk, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        return response.Response(result)


    @decorators.action(detail=False, methods=("get",), url_path="employee-pay-report")
    def employee_pay_report(self, request):
        """إعداد تقرير مدفوعات الموظفين للفترة المحددة."""
        company_raw = request.query_params.get("company", "")
        date_from_raw = request.query_params.get("date_from", "")
        date_to_raw = request.query_params.get("date_to", "")
        if not company_raw.isdigit():
            raise ValidationError({"company": "حدد الشركة المطلوبة."})
        company_id = int(company_raw)
        if not can_access_company(request.user, company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة.")
        date_from = parse_date(date_from_raw)
        date_to = parse_date(date_to_raw)
        if not date_from or not date_to or date_from > date_to:
            raise ValidationError({"date_from": "حدد فترة صحيحة بصيغة YYYY-MM-DD."})

        cycles = self.get_queryset().filter(
            company_id=company_id,
            status__in=(
                PayrollCycle.Status.POSTED,
                PayrollCycle.Status.PAYMENT_PENDING,
                PayrollCycle.Status.PAID,
            ),
            period_start__gte=date_from,
            period_end__lte=date_to,
        )
        branch_raw = request.query_params.get("branch")
        if branch_raw:
            if not branch_raw.isdigit() or not can_access_branch(request.user, int(branch_raw), company_id):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى الفرع المحدد.")
            cycles = cycles.filter(results__employee__branch_id=int(branch_raw)).distinct()

        employee_raw = request.query_params.get("employee")
        employee_id = None
        if employee_raw:
            # Employee primary keys may be integers or UUIDs; delegate parsing
            # to the model field instead of assuming a numeric identifier.
            from django.core.exceptions import ValidationError as DjangoValidationError

            try:
                employee_id = Employee._meta.pk.to_python(employee_raw)
            except (DjangoValidationError, TypeError, ValueError) as exc:
                raise ValidationError({"employee": "معرّف الموظف غير صحيح."}) from exc
            employee = Employee.objects.filter(
                pk=employee_id, company_id=company_id,
            ).select_related("branch").first()
            if not employee:
                raise ValidationError({"employee": "الموظف غير تابع للشركة المحددة."})
            if not can_access_branch(request.user, employee.branch_id, company_id):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف المحدد.")

        results = PayrollResult.objects.filter(cycle__in=cycles).select_related(
            "employee", "employee__branch", "employee__department", "employee__currency", "cycle"
        ).prefetch_related("lines", "cycle__postings")
        if branch_raw:
            results = results.filter(employee__branch_id=int(branch_raw))
        if employee_id is not None:
            results = results.filter(employee_id=employee_id)
        results = results.order_by("employee__code", "cycle__period_start")
        employees = {}
        totals = {
            "earnings": Decimal("0"), "employee_deductions": Decimal("0"),
            "employer_share": Decimal("0"), "net_pay": Decimal("0"), "company_cost": Decimal("0"),
        }
        for result in results:
            employee = result.employee
            row = employees.setdefault(employee.pk, {
                "employee_id": employee.pk,
                "employee_code": employee.code,
                "employee_name": employee.full_name_ar,
                "branch": employee.branch.name_ar,
                "department": employee.department.name_ar if employee.department_id else "",
                "currency": employee.currency.code,
                "cycle_count": 0,
                "earnings": Decimal("0"),
                "employee_deductions": Decimal("0"),
                "employer_share": Decimal("0"),
                "net_pay": Decimal("0"),
                "company_cost": Decimal("0"),
                "components": {},
                "periods": [],
            })
            row["cycle_count"] += 1
            row["earnings"] += result.earnings_total
            row["employee_deductions"] += result.employee_deductions_total
            row["employer_share"] += result.employer_share_total
            row["net_pay"] += result.net_pay
            row["company_cost"] += result.company_cost
            row["periods"].append({
                "cycle_id": result.cycle_id,
                "period_start": result.cycle.period_start,
                "period_end": result.cycle.period_end,
                "payment_date": result.cycle.payment_date,
                "status": result.cycle.status,
                "posted_at": result.cycle.posted_at,
                "paid_at": result.cycle.paid_at,
                "basic_salary": result.basic_salary_snapshot,
                "earnings": result.earnings_total,
                "employee_deductions": result.employee_deductions_total,
                "employer_share": result.employer_share_total,
                "net_pay": result.net_pay,
                "company_cost": result.company_cost,
                "journal_entries": [
                    {
                        "journal_entry_id": posting.journal_entry_id,
                        "payment_journal_entry_id": posting.payment_journal_entry_id,
                    }
                    for posting in result.cycle.postings.all()
                    if posting.branch_id == employee.branch_id
                ],
                "lines": [
                    {
                        "code": line.code_snapshot,
                        "name": line.name_snapshot,
                        "kind": line.kind_snapshot,
                        "amount": line.amount,
                        "calculation": line.calculation_snapshot,
                    }
                    for line in result.lines.all()
                    if not line.display_only
                    and line.code_snapshot not in ("EMPLOYER_SHARE_DISPLAY", "EMPLOYER_SHARE_OFFSET")
                ],
            })
            for line in result.lines.all():
                if line.code_snapshot in ("EMPLOYER_SHARE_DISPLAY", "EMPLOYER_SHARE_OFFSET"):
                    continue
                key = (line.code_snapshot, line.name_snapshot, line.kind_snapshot)
                component = row["components"].setdefault(key, Decimal("0"))
                row["components"][key] = component + line.amount
            for key in totals:
                source_key = "employee_deductions" if key == "employee_deductions" else key
                totals[key] += getattr(result, {
                    "earnings": "earnings_total",
                    "employee_deductions": "employee_deductions_total",
                    "employer_share": "employer_share_total",
                    "net_pay": "net_pay",
                    "company_cost": "company_cost",
                }[source_key])

        rows = []
        for row in employees.values():
            row["components"] = [
                {"code": code, "name": name, "kind": kind, "amount": amount}
                for (code, name, kind), amount in sorted(row["components"].items())
            ]
            rows.append(row)
        return response.Response({
            "company": company_id,
            "date_from": date_from,
            "date_to": date_to,
            "branch": int(branch_raw) if branch_raw else None,
            "currency_note": "المجاميع تعرض بعملة كل موظف؛ لا يتم جمع عملات مختلفة في إجمالي موحد.",
            "employees": rows,
            "totals": totals if len({row["currency"] for row in rows}) <= 1 else None,
            "employee_count": len(rows),
        })


    @decorators.action(detail=False, methods=("get",), url_path="statutory-report")
    def statutory_report(self, request):
        """تقارير الرواتب والضرائب والتأمينات والسلف وتكلفة العاملين من نتائج الدورات المعتمدة."""
        company_raw = request.query_params.get("company", "")
        date_from = parse_date(request.query_params.get("date_from", ""))
        date_to = parse_date(request.query_params.get("date_to", ""))
        report_type = request.query_params.get("report_type", "payroll")
        allowed_types = {"payroll", "tax", "insurance", "loans", "cost", "reconciliation"}
        if not company_raw.isdigit():
            raise ValidationError({"company": "حدد الشركة المطلوبة."})
        company_id = int(company_raw)
        if not can_access_company(request.user, company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة.")
        if not date_from or not date_to or date_from > date_to:
            raise ValidationError({"date_from": "حدد فترة صحيحة بصيغة YYYY-MM-DD."})
        if report_type not in allowed_types:
            raise ValidationError({"report_type": "نوع التقرير غير صحيح."})

        cycles = self.get_queryset().filter(
            company_id=company_id,
            status__in=(PayrollCycle.Status.POSTED, PayrollCycle.Status.PAYMENT_PENDING, PayrollCycle.Status.PAID),
            period_start__lte=date_to,
            period_end__gte=date_from,
        ).select_related("company__base_currency").prefetch_related("postings__journal_entry__lines", "postings__payment_journal_entry__lines")
        branch_raw = request.query_params.get("branch")
        if branch_raw:
            if not branch_raw.isdigit() or not can_access_branch(request.user, int(branch_raw), company_id):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى الفرع المحدد.")
            cycles = cycles.filter(results__employee__branch_id=int(branch_raw)).distinct()

        results = PayrollResult.objects.filter(cycle__in=cycles).select_related(
            "employee", "employee__branch", "employee__department", "employee__currency", "cycle"
        ).prefetch_related("lines__component").order_by(
            "employee__code", "cycle__period_start"
        )
        if branch_raw:
            results = results.filter(employee__branch_id=int(branch_raw))
        if report_type == "reconciliation":
            rows = []
            totals_by_currency = {}
            for cycle in cycles:
                for posting in cycle.postings.all():
                    if branch_raw and posting.branch_id != int(branch_raw):
                        continue
                    entries = (("استحقاق المرتبات", posting.journal_entry), ("صرف المرتبات", posting.payment_journal_entry))
                    for label, entry in entries:
                        if entry is None:
                            continue
                        lines = list(entry.lines.all())
                        debit = sum((line.debit for line in lines), Decimal("0"))
                        credit = sum((line.credit for line in lines), Decimal("0"))
                        difference = debit - credit
                        currency = cycle.company.base_currency.code
                        total = totals_by_currency.setdefault(currency, {"debit": Decimal("0"), "credit": Decimal("0"), "difference": Decimal("0")})
                        total["debit"] += debit
                        total["credit"] += credit
                        total["difference"] += difference
                        rows.append({
                            "cycle_id": cycle.pk, "period_start": cycle.period_start, "period_end": cycle.period_end,
                            "branch": posting.branch.name_ar, "currency": currency, "journal_type": label,
                            "entry_id": entry.pk, "entry_number": entry.entry_number, "entry_date": entry.entry_date,
                            "entry_status": entry.status, "debit": debit, "credit": credit, "difference": difference,
                            "balanced": entry.status == "posted" and difference == 0,
                        })
            return response.Response({
                "company": company_id, "report_type": report_type, "date_from": date_from, "date_to": date_to,
                "branch": int(branch_raw) if branch_raw else None,
                "currency_note": "المطابقة تعرض بعملة الشركة الأساسية؛ كل قيد يظهر مستقلًا حسب الفرع.",
                "row_count": len(rows), "totals_by_currency": totals_by_currency, "rows": rows,
            })
        rows = []
        totals_by_currency = {}
        for result in results:
            employee = result.employee
            base = {
                "employee_id": employee.pk,
                "employee_code": employee.code,
                "employee_name": employee.full_name_ar,
                "branch": employee.branch.name_ar,
                "department": employee.department.name_ar if employee.department_id else "",
                "currency": employee.currency.code,
                "cycle_id": result.cycle_id,
                "period_start": result.cycle.period_start,
                "period_end": result.cycle.period_end,
                "cycle_status": result.cycle.status,
            }
            currency_totals = totals_by_currency.setdefault(employee.currency.code, {
                "amount": Decimal("0"), "employee_share": Decimal("0"),
                "employer_share": Decimal("0"), "taxable_base": Decimal("0"),
                "insurance_base": Decimal("0"),
            })
            if report_type in ("payroll", "cost"):
                amount = result.net_pay if report_type == "payroll" else result.company_cost
                rows.append({
                    **base,
                    "basic_salary": result.basic_salary_snapshot,
                    "earnings": result.earnings_total,
                    "employee_deductions": result.employee_deductions_total,
                    "employer_share": result.employer_share_total,
                    "net_pay": result.net_pay,
                    "company_cost": result.company_cost,
                    "amount": amount,
                })
                currency_totals["amount"] += amount
                currency_totals["employee_share"] += result.employee_deductions_total
                currency_totals["employer_share"] += result.employer_share_total
                continue

            for line in result.lines.all():
                snapshot = line.calculation_snapshot if isinstance(line.calculation_snapshot, dict) else {}
                method = snapshot.get("method") or (line.component.method if line.component_id else "")
                include = (
                    report_type == "tax" and method == PayrollComponent.Method.PROGRESSIVE_TAX
                ) or (
                    report_type == "insurance" and method in (
                        PayrollComponent.Method.EMPLOYEE_INSURANCE, PayrollComponent.Method.EMPLOYER_INSURANCE
                    )
                ) or (
                    report_type == "loans" and line.code_snapshot.startswith("LOAN-")
                )
                if not include or line.display_only:
                    continue
                is_employer = method == PayrollComponent.Method.EMPLOYER_INSURANCE
                amount = line.amount
                row = {
                    **base,
                    "code": line.code_snapshot,
                    "name": line.name_snapshot,
                    "kind": line.kind_snapshot,
                    "method": method,
                    "amount": amount,
                    "base_amount": snapshot.get("taxable_base") if report_type == "tax" else snapshot.get("insurance_base"),
                    "taxable_base_before_insurance": snapshot.get("taxable_base_before_employee_insurance"),
                    "loan_id": snapshot.get("loan_id"),
                    "installment_id": snapshot.get("installment_id"),
                    "due_date": snapshot.get("due_date"),
                    "share_type": "employer" if is_employer else "employee",
                }
                if report_type == "insurance":
                    row["insurance_number"] = employee.insurance_number
                    row["is_insured"] = employee.is_insured
                rows.append(row)
                currency_totals["amount"] += amount
                if report_type == "tax":
                    currency_totals["taxable_base"] += Decimal(str(snapshot.get("taxable_base") or "0"))
                elif report_type == "insurance":
                    if method == PayrollComponent.Method.EMPLOYEE_INSURANCE:
                        currency_totals["insurance_base"] += Decimal(str(snapshot.get("insurance_base") or "0"))
                    currency_totals["employer_share" if is_employer else "employee_share"] += amount

        return response.Response({
            "company": company_id,
            "report_type": report_type,
            "date_from": date_from,
            "date_to": date_to,
            "branch": int(branch_raw) if branch_raw else None,
            "currency_note": "لا يتم جمع عملات مختلفة؛ تعرض المجاميع مستقلة لكل عملة.",
            "row_count": len(rows),
            "totals_by_currency": totals_by_currency,
            "rows": rows,
        })

class LoanInstallmentViewSet(viewsets.ModelViewSet):
    queryset = LoanInstallment.objects.select_related("loan", "loan__employee", "loan__employee__company").all()
    serializer_class = LoanInstallmentSerializer
    permission_classes = (WarehouseClerkExcludedPermission,)
    http_method_names = ("get", "post", "head", "options")
    filterset_fields = ("loan", "loan__employee", "loan__employee__company", "due_date", "status")

    def get_queryset(self):
        """Restrict confidential loan installments to authorized HR roles or the employee/manager."""
        qs = _scope_employee_records(self.queryset, self.request.user, employee_path="loan__employee", hr_roles=("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor"))
        company_id = self.request.query_params.get("company")
        if company_id:
            qs = qs.filter(loan__employee__company_id=company_id)
        return qs

    def perform_create(self, serializer):
        """حفظ سجل جديد بعد التحقق من الصلاحيات والعلاقات المرتبطة."""
        loan = serializer.validated_data["loan"]
        if not can_access_company(self.request.user, loan.employee.company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة.")
        if not has_company_role(self.request.user, loan.employee.company_id, ("admin", "accountant", "hr_manager", "payroll_officer")):
            raise PermissionDenied("لا تملك صلاحية إنشاء جدول أقساط السلفة.")
        if not can_access_branch(self.request.user, loan.employee.branch_id, loan.employee.company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")
        serializer.save()




class EndOfServiceRuleSetViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EndOfServiceRuleSet.objects.select_related("company").all()
    serializer_class = EndOfServiceRuleSetSerializer
    filterset_fields = ("company", "is_active")
    ordering_fields = ("effective_from", "name")

    def perform_create(self, serializer):
        company = serializer.validated_data["company"]
        self.check_company_write(company.pk, roles=("admin", "hr_manager", "payroll_officer"))
        serializer.save()

    def perform_update(self, serializer):
        company = serializer.validated_data.get("company", serializer.instance.company)
        self.check_company_write(company.pk, roles=("admin", "hr_manager", "payroll_officer"))
        serializer.save()

    def perform_destroy(self, instance):
        self.check_company_write(instance.company_id, roles=("admin", "hr_manager", "payroll_officer"))
        if instance.settlements.exists():
            raise ValidationError("لا يمكن حذف قاعدة مرتبطة بتسويات؛ عطّلها وأنشئ إصدارًا جديدًا.")
        instance.delete()


class EndOfServiceSettlementViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager")
    admin_roles = ("admin", "accountant", "hr_manager")
    queryset = EndOfServiceSettlement.objects.select_related(
        "employee", "employee__company", "employee__branch", "rule_set",
        "currency", "created_by", "approved_by", "paid_by",
    ).all()
    serializer_class = EndOfServiceSettlementSerializer
    filterset_fields = ("employee", "status", "service_end_date")
    ordering_fields = ("service_end_date", "created_at", "net_amount")

    @staticmethod
    def _service_months(start_date, end_date):
        months = (end_date.year - start_date.year) * 12 + end_date.month - start_date.month
        start_is_month_end = start_date.day == monthrange(start_date.year, start_date.month)[1]
        end_is_month_end = end_date.day == monthrange(end_date.year, end_date.month)[1]
        if end_date.day < start_date.day and not (start_is_month_end and end_is_month_end):
            months -= 1
        return max(0, months)

    @staticmethod
    def _resolve_transaction_date(requested_date, existing_journal_date=None):
        """Keep a retry on the original accrual date unless a date is explicitly supplied."""
        if requested_date:
            return parse_date(str(requested_date))
        if existing_journal_date:
            return existing_journal_date
        return timezone.localdate()

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        rule_set = serializer.validated_data["rule_set"]
        end_date = serializer.validated_data["service_end_date"]
        self.check_employee_write(employee)
        months = self._service_months(employee.hire_date, end_date)
        eligible = min(months, rule_set.max_service_months)
        salary = salary_for_date(employee, end_date)
        base = (salary * eligible * rule_set.monthly_multiplier).quantize(Decimal("0.0001"))
        leave_balance = EmployeeLeaveBalance.objects.filter(
            employee=employee, kind=LeaveRequest.Kind.ANNUAL, year=end_date.year,
        ).first()
        leave_days = max(Decimal("0"), leave_balance.available_days) if leave_balance else Decimal("0")
        payroll_rule = PayrollRuleSet.objects.filter(
            company_id=employee.company_id, is_active=True, effective_from__lte=end_date,
        ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=end_date)).order_by("-effective_from").first()
        payroll_configuration = payroll_rule.configuration if payroll_rule and isinstance(payroll_rule.configuration, dict) else {}
        try:
            leave_daily_divisor = Decimal(str(payroll_configuration.get("monthly_daily_divisor", 30)))
        except Exception as exc:
            raise ValidationError("مقسم اليوم في قواعد المرتبات غير صالح؛ راجع إعدادات الشركة.") from exc
        if not leave_daily_divisor.is_finite() or leave_daily_divisor <= 0:
            raise ValidationError("مقسم اليوم في قواعد المرتبات يجب أن يكون أكبر من صفر.")
        leave_cash = (salary / leave_daily_divisor * leave_days).quantize(Decimal("0.0001"))
        outstanding_loans = EmployeeLoan.objects.filter(
            employee=employee,
            status__in=(EmployeeLoan.Status.ACTIVE, EmployeeLoan.Status.SUSPENDED),
            issue_date__lte=end_date, outstanding_balance__gt=0,
        ).aggregate(total=Sum("outstanding_balance"))["total"] or Decimal("0")
        outstanding_loans = outstanding_loans.quantize(Decimal("0.0001"))
        extras = serializer.validated_data.get("additional_entitlements", Decimal("0"))
        deductions = serializer.validated_data.get("deductions", Decimal("0"))
        net = base + leave_cash + extras - deductions - outstanding_loans
        if net <= 0:
            raise ValidationError({"deductions": "صافي التسوية بعد خصم السلف والخصومات يجب أن يكون أكبر من صفر."})
        serializer.save(
            service_start_date=employee.hire_date,
            service_months=months,
            eligible_months=eligible,
            basic_salary_snapshot=salary,
            monthly_multiplier_snapshot=rule_set.monthly_multiplier,
            max_service_months_snapshot=rule_set.max_service_months,
            base_entitlement=base,
            leave_balance_days_snapshot=leave_days,
            leave_daily_divisor_snapshot=leave_daily_divisor,
            leave_cash_snapshot=leave_cash,
            outstanding_loans_snapshot=outstanding_loans,
            net_amount=net,
            currency=employee.currency,
            status=EndOfServiceSettlement.Status.DRAFT,
            created_by=self.request.user,
        )

    def perform_update(self, serializer):
        settlement = serializer.instance
        self.check_employee_write(settlement.employee, admin_only=True)
        if settlement.status != EndOfServiceSettlement.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل تسوية بعد إرسالها للاعتماد.")
        extras = serializer.validated_data.get("additional_entitlements", settlement.additional_entitlements)
        deductions = serializer.validated_data.get("deductions", settlement.deductions)
        net = (
            settlement.base_entitlement + settlement.leave_cash_snapshot + extras
            - deductions - settlement.outstanding_loans_snapshot
        )
        if net <= 0:
            raise ValidationError({"deductions": "صافي التسوية بعد خصم السلف والخصومات يجب أن يكون أكبر من صفر."})
        serializer.save(net_amount=net)

    def perform_destroy(self, instance):
        self.check_employee_write(instance.employee, admin_only=True)
        if instance.status != EndOfServiceSettlement.Status.DRAFT:
            raise ValidationError("لا يمكن حذف تسوية أُرسلت للاعتماد أو تمت معالجتها.")
        instance.delete()

    @decorators.action(detail=True, methods=("post",), url_path="clear-custody")
    @transaction.atomic
    def clear_custody(self, request, pk=None):
        """Record an explicit custody handover before the final settlement can be submitted."""
        settlement = EndOfServiceSettlement.objects.select_for_update(of=("self",)).get(pk=self.get_object().pk)
        self.check_employee_write(settlement.employee, admin_only=True)
        if settlement.status != EndOfServiceSettlement.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل إخلاء العهدة بعد إرسال التسوية للاعتماد.")
        notes = str(request.data.get("notes", "")).strip()
        if not notes:
            raise ValidationError({"notes": "سجّل نتيجة مراجعة العهدة والأصول والمستندات قبل تأكيد الإخلاء."})

        # Do not accept a self-attestation while company fixed assets are still
        # assigned to this employee. The asset must first be handed over through
        # the asset-movement workflow and its approval must update the custodian.
        from assets.models import FixedAsset

        outstanding_assets = list(
            FixedAsset.objects.filter(
                company_id=settlement.employee.company_id,
                custodian_employee_id=settlement.employee_id,
                status=FixedAsset.Status.ACTIVE,
            )
            .select_related("branch")
            .order_by("code")
            .values("code", "name_ar", "branch__name_ar")[:51]
        )
        if outstanding_assets:
            asset_labels = [
                f"{row['code']} — {row['name_ar']} ({row['branch__name_ar']})"
                for row in outstanding_assets[:50]
            ]
            extra = "، وتوجد أصول أخرى." if len(outstanding_assets) > 50 else ""
            raise ValidationError({
                "assets": [
                    "لا يمكن تأكيد إخلاء العهدة قبل نقل الأصول المسجلة باسم الموظف واعتماد حركاتها.",
                    *asset_labels,
                    *([extra] if extra else []),
                ]
            })

        settlement.custody_cleared = True
        settlement.custody_clearance_notes = notes
        settlement.custody_cleared_by = request.user
        settlement.custody_cleared_at = timezone.now()
        settlement.save(update_fields=("custody_cleared", "custody_clearance_notes", "custody_cleared_by", "custody_cleared_at", "updated_at"))
        return response.Response(self.get_serializer(settlement).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def submit(self, request, pk=None):
        settlement = EndOfServiceSettlement.objects.select_for_update(of=("self",)).get(pk=self.get_object().pk)
        self.check_employee_write(settlement.employee, admin_only=True)
        if settlement.status != EndOfServiceSettlement.Status.DRAFT:
            raise ValidationError("لا يمكن إرسال التسوية إلا من حالة المسودة.")
        if not settlement.custody_cleared:
            raise ValidationError("لا يمكن إرسال التسوية قبل تسجيل إخلاء العهدة ومراجعة الأصول والمستندات.")
        settlement.status = EndOfServiceSettlement.Status.PENDING
        settlement.submitted_at = timezone.now()
        settlement.save(update_fields=("status", "submitted_at", "updated_at"))
        return response.Response(self.get_serializer(settlement).data)

    def _decide(self, request, approve):
        settlement = EndOfServiceSettlement.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company",
        ).get(pk=self.get_object().pk)
        self.check_employee_write(settlement.employee, admin_only=True)
        if settlement.status != EndOfServiceSettlement.Status.PENDING:
            raise ValidationError("التسوية ليست في انتظار الاعتماد.")
        if settlement.created_by_id == request.user.pk or settlement.employee.user_id == request.user.pk:
            raise PermissionDenied("لا يجوز اعتماد أو رفض تسوية أنشأتها أو تخصك.")
        settlement.status = (
            EndOfServiceSettlement.Status.APPROVED if approve
            else EndOfServiceSettlement.Status.REJECTED
        )
        if approve:
            settlement.approved_by = request.user
            settlement.approved_at = timezone.now()
            settlement.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
        else:
            settlement.save(update_fields=("status", "updated_at"))
        return response.Response(self.get_serializer(settlement).data)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def approve(self, request, pk=None):
        """اعتماد تسوية نهاية الخدمة بعد التحقق من فصل الصلاحيات."""
        return self._decide(request, True)

    @decorators.action(detail=True, methods=("post",))
    @transaction.atomic
    def reject(self, request, pk=None):
        """رفض تسوية نهاية الخدمة مع الاحتفاظ بأثر القرار."""
        return self._decide(request, False)

    @decorators.action(detail=True, methods=("post",), url_path="pay")
    @transaction.atomic
    def pay(self, request, pk=None):
        """إثبات مصروف نهاية الخدمة والتزام الموظف، ثم سداد الالتزام من الخزينة مرة واحدة."""
        from accounting.models import ChartOfAccount, JournalEntry, JournalLine
        from accounting.services import post_journal

        settlement = EndOfServiceSettlement.objects.select_for_update(of=("self",)).select_related(
            "employee", "employee__company__base_currency", "employee__branch",
            "treasury_transaction", "treasury_transaction__source_account",
            "treasury_transaction__counter_account", "settlement_journal_entry",
            "settlement_expense_account", "settlement_payable_account",
        ).get(pk=self.get_object().pk)
        employee = settlement.employee
        self.check_employee_write(employee)
        if not has_company_role(request.user, employee.company_id, ("admin", "accountant")):
            raise PermissionDenied("صرف تسوية نهاية الخدمة متاح للمحاسب أو مدير الشركة فقط.")

        if settlement.status == EndOfServiceSettlement.Status.PAID:
            return response.Response(self.get_serializer(settlement).data)
        if settlement.status != EndOfServiceSettlement.Status.APPROVED:
            raise ValidationError("لا يمكن صرف التسوية قبل اعتمادها.")
        if settlement.currency_id != employee.company.base_currency_id:
            raise ValidationError("صرف نهاية الخدمة يتطلب أن تكون عملة التسوية هي العملة الأساسية للشركة.")

        transaction_date = self._resolve_transaction_date(
            request.data.get("transaction_date"),
            settlement.settlement_journal_entry.entry_date
            if settlement.settlement_journal_entry_id else None,
        )
        if not transaction_date:
            raise ValidationError({"transaction_date": "تاريخ الصرف غير صحيح؛ استخدم YYYY-MM-DD."})
        fiscal_year = FiscalYear.objects.filter(
            company_id=employee.company_id,
            start_date__lte=transaction_date,
            end_date__gte=transaction_date,
            status=FiscalYear.Status.OPEN,
        ).first()
        if not fiscal_year:
            raise ValidationError({"transaction_date": "لا توجد سنة مالية مفتوحة تغطي تاريخ الصرف والإثبات المحاسبي."})

        try:
            treasury_account_id = int(request.data.get("treasury_account_id"))
            expense_account_id = int(request.data.get("expense_account_id"))
            payable_account_id = int(request.data.get("payable_account_id"))
        except (TypeError, ValueError):
            raise ValidationError({
                "treasury_account_id": "حدد حساب الخزينة أو البنك.",
                "expense_account_id": "حدد حساب مصروف نهاية الخدمة.",
                "payable_account_id": "حدد حساب مستحقات نهاية الخدمة.",
            }) from None

        treasury_account = TreasuryAccount.objects.select_for_update(of=("self",)).select_related(
            "account", "company__base_currency", "branch",
        ).filter(pk=treasury_account_id, company_id=employee.company_id).first()
        if not treasury_account or not treasury_account.is_active:
            raise ValidationError({"treasury_account_id": "حساب الخزينة غير موجود أو غير نشط."})
        if treasury_account.currency_code != employee.company.base_currency.code:
            raise ValidationError({"treasury_account_id": "اختر خزينة بالعملة الأساسية للشركة."})
        if treasury_account.branch_id and treasury_account.branch_id != employee.branch_id:
            raise ValidationError({"treasury_account_id": "حساب الخزينة لا يتبع فرع الموظف."})
        if not can_access_branch(request.user, employee.branch_id, employee.company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى فرع الموظف.")

        expense_account = ChartOfAccount.objects.select_for_update(of=("self",)).filter(
            pk=expense_account_id, company_id=employee.company_id,
            nature=ChartOfAccount.Nature.EXPENSE, is_active=True,
            is_group=False, allow_posting=True,
        ).first()
        if not expense_account:
            raise ValidationError({"expense_account_id": "اختر حساب مصروف نشطًا وتفصيليًا وقابلًا للترحيل."})
        payable_account = ChartOfAccount.objects.select_for_update(of=("self",)).filter(
            pk=payable_account_id, company_id=employee.company_id,
            nature=ChartOfAccount.Nature.LIABILITY, is_active=True,
            is_group=False, allow_posting=True,
        ).first()
        if not payable_account:
            raise ValidationError({"payable_account_id": "اختر حساب التزامات نشطًا وتفصيليًا وقابلًا للترحيل."})
        if payable_account.pk == treasury_account.account_id:
            raise ValidationError({"payable_account_id": "حساب المستحقات يجب أن يختلف عن حساب الخزينة."})

        if settlement.settlement_journal_entry_id:
            if (
                settlement.settlement_journal_entry.status != JournalEntry.Status.POSTED
                or settlement.settlement_journal_entry.entry_date != transaction_date
                or settlement.settlement_journal_entry.fiscal_year_id != fiscal_year.pk
                or settlement.settlement_expense_account_id != expense_account.pk
                or settlement.settlement_payable_account_id != payable_account.pk
            ):
                raise ValidationError("قيد إثبات الاستحقاق موجود بالفعل؛ لا يمكن تغيير حساباته أو إعادة إنشائه.")
        else:
            loans = list(EmployeeLoan.objects.select_for_update(of=("self",)).filter(
                employee=employee,
                status__in=(EmployeeLoan.Status.ACTIVE, EmployeeLoan.Status.SUSPENDED),
                issue_date__lte=settlement.service_end_date,
                outstanding_balance__gt=0,
            ).select_related("receivable_account").order_by("receivable_account_id", "pk"))
            loan_total = sum((loan.outstanding_balance for loan in loans), Decimal("0")).quantize(Decimal("0.0001"))
            if loan_total != settlement.outstanding_loans_snapshot:
                raise ValidationError(
                    "رصيد سلف الموظف تغير بعد إعداد التسوية؛ أوقفنا الإثبات حتى لا يُخصم أو يُسدد رصيد غير مطابق. راجع التسوية وأنشئ نسخة مصححة."
                )
            loan_accounts = {}
            for loan in loans:
                account = loan.receivable_account
                if not account or (
                    account.company_id != employee.company_id
                    or account.nature != ChartOfAccount.Nature.ASSET
                    or account.pk in (treasury_account.account_id, payable_account.pk)
                    or not account.is_active or account.is_group or not account.allow_posting
                ):
                    raise ValidationError(
                        f"السلفة {loan.reference} لا ترتبط بحساب ذمم موظفين نشط وصالح؛ عالج ربط حساب السلفة قبل إثبات التسوية."
                    )
                loan_accounts[account.pk] = loan_accounts.get(account.pk, Decimal("0")) + loan.outstanding_balance

            # Manual deductions reduce the recognized EOS expense; employee loans
            # are credited to their original receivable accounts.
            expense_amount = (
                settlement.base_entitlement + settlement.leave_cash_snapshot
                + settlement.additional_entitlements - settlement.deductions
            ).quantize(Decimal("0.0001"))
            if expense_amount != (settlement.net_amount + loan_total).quantize(Decimal("0.0001")):
                raise ValidationError("تفاصيل الاستحقاق والخصومات والسلف لا تتوازن؛ راجع مكونات التسوية.")

            entry_number = f"EOS-ACCR-{settlement.pk}"
            if JournalEntry.objects.filter(
                company_id=employee.company_id, fiscal_year=fiscal_year, entry_number=entry_number,
            ).exists():
                raise ValidationError("رقم قيد إثبات نهاية الخدمة مستخدم بالفعل؛ راجع سجل القيود قبل المتابعة.")
            entry = JournalEntry.objects.create(
                company=employee.company, branch=employee.branch, fiscal_year=fiscal_year,
                entry_number=entry_number, entry_date=transaction_date,
                description=f"إثبات استحقاق نهاية خدمة الموظف {employee.full_name_ar}"[:500],
                source_type=JournalEntry.Source.MANUAL, created_by=request.user,
            )
            JournalLine.objects.create(
                entry=entry, account=expense_account, debit=expense_amount, credit=0,
                description=f"مصروف نهاية خدمة الموظف {employee.full_name_ar}"[:300],
                cost_center=employee.cost_center,
            )
            JournalLine.objects.create(
                entry=entry, account=payable_account, debit=0, credit=settlement.net_amount,
                description=f"مستحقات نهاية خدمة الموظف {employee.full_name_ar}"[:300],
                cost_center=employee.cost_center,
            )
            for account_id, amount in sorted(loan_accounts.items()):
                JournalLine.objects.create(
                    entry=entry, account_id=account_id, debit=0, credit=amount,
                    description=f"مقاصة رصيد سلف الموظف {employee.full_name_ar}"[:300],
                    cost_center=employee.cost_center,
                )
            try:
                entry = post_journal(entry.pk, actor=request.user)
            except DjangoValidationError as exc:
                detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
                raise ValidationError(detail) from exc

            # The journal has now offset each employee-loan receivable. Keep the
            # HR subledger and its installment schedule in sync in the same
            # transaction; otherwise the same loan would be deducted again later.
            for loan in loans:
                installments = list(
                    LoanInstallment.objects.select_for_update()
                    .filter(loan=loan)
                    .exclude(status__in=(LoanInstallment.Status.PAID, LoanInstallment.Status.WAIVED))
                    .order_by("due_date", "pk")
                )
                if installments:
                    scheduled_remaining = sum(
                        (item.amount - item.paid_amount for item in installments),
                        Decimal("0"),
                    ).quantize(Decimal("0.0001"))
                    if scheduled_remaining != loan.outstanding_balance:
                        raise ValidationError(
                            f"جدول أقساط السلفة {loan.reference} لا يطابق رصيدها المتبقي؛ "
                            "تم إيقاف التسوية حتى تتم مطابقة الأقساط والرصيد."
                        )
                    for installment in installments:
                        installment.paid_amount = installment.amount
                        installment.status = LoanInstallment.Status.PAID
                        installment.paid_date = transaction_date
                        installment.save(update_fields=("paid_amount", "status", "paid_date"))
                loan.outstanding_balance = Decimal("0")
                loan.status = EmployeeLoan.Status.SETTLED
                loan.save(update_fields=("outstanding_balance", "status"))

            settlement.settlement_expense_account = expense_account
            settlement.settlement_payable_account = payable_account
            settlement.settlement_journal_entry = entry
            settlement.save(update_fields=(
                "settlement_expense_account", "settlement_payable_account",
                "settlement_journal_entry", "updated_at",
            ))

        treasury_doc = settlement.treasury_transaction
        if treasury_doc and treasury_doc.status == TreasuryTransaction.Status.POSTED:
            if (
                treasury_doc.counter_account_id != payable_account.pk
                or treasury_doc.source_account_id != treasury_account.pk
                or treasury_doc.amount != settlement.net_amount
                or treasury_doc.transaction_date != transaction_date
                or treasury_doc.fiscal_year_id != fiscal_year.pk
            ):
                raise ValidationError("سند الخزينة المرحّل لا يطابق حسابات ومبلغ وتاريخ تسوية نهاية الخدمة.")
            settlement.status = EndOfServiceSettlement.Status.PAID
            settlement.paid_by = request.user
            settlement.paid_at = timezone.now()
            settlement.save(update_fields=("status", "paid_by", "paid_at", "updated_at"))
            return response.Response(self.get_serializer(settlement).data)

        if treasury_doc is None:
            treasury_doc = TreasuryTransaction(
                company=employee.company,
                branch=employee.branch,
                fiscal_year=fiscal_year,
                source_account=treasury_account,
                counter_account=payable_account,
                kind=TreasuryTransaction.Kind.PAYMENT,
                document_number=f"EOS-{settlement.pk}",
                transaction_date=transaction_date,
                amount=settlement.net_amount,
                description=f"سداد مستحقات نهاية خدمة الموظف {employee.full_name_ar}"[:500],
                reference=f"EOS:{settlement.pk}",
                cash_flow_category=TreasuryTransaction.CashFlowCategory.OPERATING,
                created_by=request.user,
            )
            try:
                treasury_doc.full_clean()
                treasury_doc.save()
            except DjangoValidationError as exc:
                detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
                raise ValidationError(detail) from exc
            settlement.treasury_transaction = treasury_doc
            settlement.save(update_fields=("treasury_transaction", "updated_at"))
            refresh_financial_approval(
                FinancialApprovalRequest.DocumentType.TREASURY_PAYMENT,
                treasury_doc, request.user,
            )
        else:
            if treasury_doc.status != TreasuryTransaction.Status.DRAFT:
                raise ValidationError("سند صرف التسوية ملغي أو معكوس؛ يلزم إجراء تصحيح موثق قبل إعادة الصرف.")
            if (
                treasury_doc.amount != settlement.net_amount
                or treasury_doc.company_id != employee.company_id
                or treasury_doc.kind != TreasuryTransaction.Kind.PAYMENT
                or treasury_doc.source_account_id != treasury_account.pk
                or treasury_doc.counter_account_id != payable_account.pk
                or treasury_doc.transaction_date != transaction_date
                or treasury_doc.fiscal_year_id != fiscal_year.pk
            ):
                raise ValidationError("بيانات سند الصرف لا تطابق التسوية وحساب الالتزام المعتمدين.")

        try:
            post_treasury_transaction(treasury_doc.pk, request.user)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            if getattr(exc, "code", None) == "approval_required":
                return response.Response({
                    **self.get_serializer(settlement).data,
                    "approval_pending": True,
                    "detail": "تم إثبات مصروف والتزام نهاية الخدمة، وأُعد سند السداد؛ يلزم اعتماد الصرف المالي قبل ترحيل الخزينة.",
                }, status=status.HTTP_202_ACCEPTED)
            raise ValidationError(detail) from exc

        treasury_doc.refresh_from_db()
        if treasury_doc.status != TreasuryTransaction.Status.POSTED:
            raise ValidationError("لم يكتمل ترحيل سند السداد؛ لم يتم تسجيل التسوية كمدفوعة.")
        settlement.status = EndOfServiceSettlement.Status.PAID
        settlement.paid_by = request.user
        settlement.paid_at = timezone.now()
        settlement.save(update_fields=("status", "paid_by", "paid_at", "updated_at"))
        return response.Response(self.get_serializer(settlement).data, status=status.HTTP_200_OK)



class EmployeeInsuranceEventViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeInsuranceEvent.objects.select_related("employee", "employee__company", "employee__branch").all()
    serializer_class = EmployeeInsuranceEventSerializer
    filterset_fields = ("employee", "action", "effective_date")
    ordering_fields = ("effective_date", "created_at")
    http_method_names = ("get", "post", "head", "options")

    @transaction.atomic
    def perform_create(self, serializer):
        employee = Employee.objects.select_for_update().select_related("company", "branch").get(
            pk=serializer.validated_data["employee"].pk
        )
        self.check_employee_write(employee)
        action = serializer.validated_data["action"]
        if action == EmployeeInsuranceEvent.Action.ENROLLED and employee.is_insured:
            raise ValidationError("الموظف خاضع للتأمينات بالفعل؛ استخدم حركة تعديل الأجر.")
        if action in (EmployeeInsuranceEvent.Action.WAGE_CHANGED, EmployeeInsuranceEvent.Action.SUSPENDED, EmployeeInsuranceEvent.Action.WITHDRAWN) and not employee.is_insured:
            raise ValidationError("لا يمكن تنفيذ الحركة؛ الموظف غير نشط تأمينيًا.")
        if action == EmployeeInsuranceEvent.Action.REACTIVATED and employee.is_insured:
            raise ValidationError("اشتراك الموظف نشط بالفعل.")
        if action in (EmployeeInsuranceEvent.Action.ENROLLED, EmployeeInsuranceEvent.Action.REACTIVATED) and not employee.insurance_number:
            raise ValidationError("أدخل الرقم التأميني في ملف الموظف أولًا.")
        wage = serializer.validated_data.get("insurance_wage_snapshot", employee.insurance_wage)
        if action in (EmployeeInsuranceEvent.Action.ENROLLED, EmployeeInsuranceEvent.Action.REACTIVATED, EmployeeInsuranceEvent.Action.WAGE_CHANGED) and wage <= 0:
            raise ValidationError({"insurance_wage_snapshot": "الأجر التأميني يجب أن يكون أكبر من صفر."})
        if action in (EmployeeInsuranceEvent.Action.SUSPENDED, EmployeeInsuranceEvent.Action.WITHDRAWN):
            wage = employee.insurance_wage
        serializer.save(insurance_wage_snapshot=wage, created_by=self.request.user)
        employee.is_insured = action in (
            EmployeeInsuranceEvent.Action.ENROLLED,
            EmployeeInsuranceEvent.Action.WAGE_CHANGED,
            EmployeeInsuranceEvent.Action.REACTIVATED,
        )
        employee.insurance_wage = wage
        employee.save(update_fields=("is_insured", "insurance_wage", "updated_at"))


class EmployeeBenefitViewSet(EmployeeScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = EmployeeBenefit.objects.select_related("employee", "employee__company", "employee__branch", "employee__currency").all()
    serializer_class = EmployeeBenefitSerializer
    filterset_fields = ("employee", "benefit_type", "status")
    ordering_fields = ("effective_from", "effective_to", "created_at")
    http_method_names = ("get", "post", "patch", "head", "options")

    def perform_create(self, serializer):
        employee = serializer.validated_data["employee"]
        self.check_employee_write(employee)
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        benefit = serializer.instance
        self.check_employee_write(benefit.employee)
        if benefit.status == EmployeeBenefit.Status.ENDED:
            raise ValidationError("الميزة المنتهية سجل تاريخي ولا يمكن تعديلها.")
        if benefit.effective_from <= timezone.localdate():
            allowed = {"status", "effective_to", "notes"}
            if set(serializer.validated_data) - allowed:
                raise ValidationError("لا تعدّل القيم المالية لميزة سارية؛ أنهِ السجل وأنشئ سجلًا جديدًا بالتكلفة الصحيحة.")
        serializer.save()

    def perform_destroy(self, instance):
        self.check_employee_write(instance.employee, admin_only=True)
        raise ValidationError("لا يُحذف سجل المزايا؛ غيّر حالته إلى منتهية للحفاظ على التاريخ.")


class SalaryIncreaseDecisionViewSet(CompanyScopedViewSet):
    read_roles = ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
    write_roles = ("admin", "accountant", "hr_manager", "payroll_officer")
    admin_roles = ("admin", "hr_manager")
    queryset = SalaryIncreaseDecision.objects.select_related(
        "company", "department", "created_by", "approved_by", "applied_by",
    ).prefetch_related("lines__employee").all()
    serializer_class = SalaryIncreaseDecisionSerializer
    filterset_fields = ("company", "status", "effective_month", "scope", "department")
    ordering_fields = ("effective_month", "issued_on", "created_at")

    def perform_create(self, serializer):
        company = serializer.validated_data["company"]
        self.check_company_write(company.pk)
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.status != SalaryIncreaseDecision.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل قرار معتمد أو مطبق.")
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if instance.status != SalaryIncreaseDecision.Status.DRAFT:
            raise ValidationError("لا يمكن حذف قرار معتمد أو مطبق.")
        super().perform_destroy(instance)

    @decorators.action(detail=True, methods=("get", "post"))
    def preview(self, request, pk=None):
        from .salary_increase_services import preview_salary_increase
        decision = self.get_object()
        self.check_company_write(decision.company_id, roles=self.read_roles)
        try:
            return response.Response(preview_salary_increase(decision))
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise

    @decorators.action(detail=True, methods=("post",))
    def approve(self, request, pk=None):
        from .salary_increase_services import approve_salary_increase
        decision = self.get_object()
        self.check_company_write(decision.company_id, roles=self.admin_roles)
        try:
            result = approve_salary_increase(decision.pk, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        decision.refresh_from_db()
        return response.Response({"decision": self.get_serializer(decision).data, "preview": result})

    @decorators.action(detail=True, methods=("post",))
    def apply(self, request, pk=None):
        from .salary_increase_services import apply_salary_increase
        decision = self.get_object()
        self.check_company_write(decision.company_id, roles=self.admin_roles)
        try:
            result = apply_salary_increase(decision.pk, request.user)
        except Exception as exc:
            from django.core.exceptions import ValidationError as DjangoValidationError
            if isinstance(exc, DjangoValidationError):
                raise ValidationError(exc.messages) from exc
            raise
        decision.refresh_from_db()
        return response.Response({"decision": self.get_serializer(decision).data, "result": result})
