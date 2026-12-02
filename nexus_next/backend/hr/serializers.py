from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers
from companies.identity import EmployeeActorNameField

from companies.models import CompanyMembership

from .security import sensitive_value_hash

from .models import (
    AttendanceRecord, Department, Employee, EmployeeBonusRun, EndOfServiceRuleSet, EndOfServiceSettlement, EmployeeBusinessTrip, EmployeeDisciplinaryAction, EmployeeComponent, EmployeeLoan, EmployeeSalaryHistory, EmployeeFamilyMember, EmployeeContract, EmployeeEmploymentEvent, LoanInstallment,
    JobGrade, JobPosition, LeaveRequest, EmployeeLeaveBalance, PayrollComponent, PayrollCycle, PayrollResult,
    PayrollRuleSet, RecruitmentRequest, RecruitmentCandidate, RecruitmentInterview, RecruitmentOffer, EmployeeInsuranceEvent, EmployeeBenefit,
    SalaryIncreaseDecision,
)


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = "__all__"

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        company = attrs.get("company", getattr(self.instance, "company", None))
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        if branch and company and branch.company_id != company.pk:
            raise serializers.ValidationError({"branch": "الفرع يجب أن يتبع نفس الشركة."})
        if parent and company and parent.company_id != company.pk:
            raise serializers.ValidationError({"parent": "الإدارة الأعلى يجب أن تتبع نفس الشركة."})
        ancestor = parent
        visited = set()
        while ancestor:
            if ancestor.pk in visited:
                raise serializers.ValidationError({"parent": "يوجد تسلسل إداري دائري بالفعل."})
            visited.add(ancestor.pk)
            if self.instance and ancestor.pk == self.instance.pk:
                raise serializers.ValidationError({"parent": "لا يمكن تكوين دورة في التسلسل الإداري."})
            ancestor = ancestor.parent
        return attrs


class JobGradeSerializer(serializers.ModelSerializer):
    class Meta:
        model = JobGrade
        fields = "__all__"

    def validate(self, attrs):
        minimum = attrs.get("min_salary", getattr(self.instance, "min_salary", None))
        maximum = attrs.get("max_salary", getattr(self.instance, "max_salary", None))
        if minimum is not None and minimum < 0:
            raise serializers.ValidationError({"min_salary": "الحد الأدنى للراتب لا يمكن أن يكون سالبًا."})
        if maximum is not None and maximum < 0:
            raise serializers.ValidationError({"max_salary": "الحد الأقصى للراتب لا يمكن أن يكون سالبًا."})
        if minimum is not None and maximum is not None and maximum < minimum:
            raise serializers.ValidationError({"max_salary": "الحد الأقصى أقل من الحد الأدنى."})
        return attrs


class JobPositionSerializer(serializers.ModelSerializer):
    active_employee_count = serializers.SerializerMethodField()
    vacancies = serializers.SerializerMethodField()

    class Meta:
        model = JobPosition
        fields = "__all__"

    def get_active_employee_count(self, obj):
        return Employee.objects.filter(company_id=obj.company_id, position_id=obj.pk, status=Employee.Status.ACTIVE).count()

    def get_vacancies(self, obj):
        reserved = RecruitmentRequest.objects.filter(
            position_id=obj.pk, status=RecruitmentRequest.Status.APPROVED,
        ).prefetch_related("candidates")
        reserved_count = sum(
            max(
                item.headcount - sum(
                    1 for candidate in item.candidates.all()
                    if candidate.stage == RecruitmentCandidate.Stage.HIRED
                ),
                0,
            )
            for item in reserved
        )
        return max(obj.approved_headcount - self.get_active_employee_count(obj) - reserved_count, 0)

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        company = attrs.get("company", getattr(self.instance, "company", None))
        department = attrs.get("department", getattr(self.instance, "department", None))
        grade = attrs.get("grade", getattr(self.instance, "grade", None))
        if department and company and department.company_id != company.pk:
            raise serializers.ValidationError({"department": "الإدارة يجب أن تتبع نفس الشركة."})
        if grade and company and grade.company_id != company.pk:
            raise serializers.ValidationError({"grade": "الدرجة الوظيفية يجب أن تتبع نفس الشركة."})
        if attrs.get("approved_headcount", getattr(self.instance, "approved_headcount", 0)) < 0:
            raise serializers.ValidationError({"approved_headcount": "العدد المعتمد لا يمكن أن يكون سالبًا."})
        return attrs


class RecruitmentRequestSerializer(serializers.ModelSerializer):
    requested_by_name = EmployeeActorNameField(source="requested_by", read_only=True, allow_null=True)
    approved_by_name = EmployeeActorNameField(source="approved_by", read_only=True, allow_null=True)

    class Meta:
        model = RecruitmentRequest
        fields = "__all__"
        read_only_fields = ("status", "requested_by", "requested_by_name", "approved_by", "approved_by_name", "approved_at", "created_at", "updated_at")

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        department = attrs.get("department", getattr(self.instance, "department", None))
        position = attrs.get("position", getattr(self.instance, "position", None))
        if branch and company and branch.company_id != company.pk:
            raise serializers.ValidationError({"branch": "الفرع لا يتبع الشركة المحددة."})
        if department and company and department.company_id != company.pk:
            raise serializers.ValidationError({"department": "الإدارة لا تتبع الشركة المحددة."})
        if position and company and position.company_id != company.pk:
            raise serializers.ValidationError({"position": "المسمى لا يتبع الشركة المحددة."})
        if department and position and position.department_id not in (None, department.pk):
            raise serializers.ValidationError({"department": "الإدارة لا تطابق المسمى الوظيفي."})
        if attrs.get("headcount", getattr(self.instance, "headcount", 1)) < 1:
            raise serializers.ValidationError({"headcount": "عدد الوظائف المطلوبة يجب أن يكون واحدًا على الأقل."})
        return attrs


class RecruitmentCandidateSerializer(serializers.ModelSerializer):
    request_status = serializers.CharField(source="request.status", read_only=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            self.fields["request"].read_only = True

    class Meta:
        model = RecruitmentCandidate
        fields = "__all__"
        read_only_fields = ("stage", "employee", "created_at", "updated_at")

    def validate_request(self, value):
        if value.status != RecruitmentRequest.Status.APPROVED:
            raise serializers.ValidationError("لا يمكن إضافة مرشحين قبل اعتماد طلب التوظيف.")
        return value


class RecruitmentInterviewSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            self.fields["candidate"].read_only = True

    class Meta:
        model = RecruitmentInterview
        fields = "__all__"
        read_only_fields = ("interviewer", "created_at")

    def validate_candidate(self, value):
        if value.request.status != RecruitmentRequest.Status.APPROVED:
            raise serializers.ValidationError("طلب التوظيف غير معتمد.")
        return value

    def validate_score(self, value):
        if value is not None and not (0 <= value <= 100):
            raise serializers.ValidationError("درجة المقابلة يجب أن تكون بين صفر و100.")
        return value


class RecruitmentOfferSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            self.fields["candidate"].read_only = True

    class Meta:
        model = RecruitmentOffer
        fields = "__all__"
        read_only_fields = ("status", "accepted_at", "created_at")

    def validate(self, attrs):
        candidate = attrs.get("candidate", getattr(self.instance, "candidate", None))
        currency = attrs.get("currency", getattr(self.instance, "currency", None))
        salary = attrs.get("salary", getattr(self.instance, "salary", 0))
        start_date = attrs.get("proposed_start_date", getattr(self.instance, "proposed_start_date", None))
        end_date = attrs.get("contract_end_date", getattr(self.instance, "contract_end_date", None))
        if end_date and start_date and end_date < start_date:
            raise serializers.ValidationError({"contract_end_date": "نهاية العقد تسبق تاريخ بدء العمل."})
        if candidate and candidate.request.status != RecruitmentRequest.Status.APPROVED:
            raise serializers.ValidationError({"candidate": "طلب التوظيف غير معتمد."})
        if candidate and currency and currency.pk != candidate.request.company.base_currency_id:
            raise serializers.ValidationError({"currency": "عملة العرض يجب أن تطابق العملة الأساسية للشركة."})
        if salary < 0:
            raise serializers.ValidationError({"salary": "الراتب لا يمكن أن يكون سالبًا."})
        return attrs


class EmployeeSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name_ar", read_only=True)
    department_name = serializers.CharField(source="department.name_ar", read_only=True)
    position_name = serializers.CharField(source="position.name_ar", read_only=True)
    currency_code = serializers.CharField(source="currency.code", read_only=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        company_id = getattr(self.instance, "company_id", None)
        if company_id is None and request:
            company_id = request.query_params.get("company")
        if company_id is None:
            company_id = self.initial_data.get("company") if hasattr(self, "initial_data") else None
        role = None
        if user and user.is_authenticated and company_id:
            role = CompanyMembership.objects.filter(
                user=user, company_id=company_id, is_active=True,
            ).values_list("role", flat=True).first()
        self._membership_role = role
        self._can_view_compensation = bool(
            user and user.is_authenticated and (
                user.is_superuser or user.has_perm("hr.view_sensitive_employee_data")
                or role in ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
                or getattr(self.instance, "user_id", None) == user.pk
            )
        )
        if request is not None and not self._can_view_compensation:
            for field in ("basic_salary", "insurance_wage", "payment_method", "bank_name"):
                if field in self.fields:
                    self.fields[field].read_only = True
        if request is not None and isinstance(self.instance, Employee) and not self._can_view_sensitive_data(self.instance):
            for field in ("national_id", "insurance_number", "bank_account"):
                if field in self.fields:
                    self.fields[field].read_only = True

    # HR officers can manage employee records without receiving bank details.
    def _can_view_sensitive_data(self, instance):
        request = self.context.get("request")
        user = getattr(request, "user", None)
        return bool(
            user and user.is_authenticated and (
                instance.user_id == user.pk
                or (instance.manager_id and instance.manager.user_id == user.pk)
                or user.has_perm("hr.view_sensitive_employee_data")
                or self._membership_role in ("admin", "accountant", "hr_manager", "hr_auditor")
            )
        )

    def to_representation(self, instance):
        """Expose only the employee data permitted by the current company role."""
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        can_view_compensation = self._can_view_compensation or bool(
            user and user.is_authenticated and instance.user_id == user.pk
        )
        if not self._can_view_sensitive_data(instance):
            for field in ("national_id", "insurance_number"):
                data[field] = "••••••••" if data[field] else ""
            # Bank account details are never returned to users without
            # explicit sensitive-data access.
            data.pop("bank_account", None)
        if not can_view_compensation:
            for field in ("basic_salary", "insurance_wage", "payment_method", "bank_name"):
                data.pop(field, None)
        return data

    class Meta:
        model = Employee
        fields = (
            "id", "company", "user", "code", "full_name_ar", "full_name_en", "birth_date", "national_id",
            "insurance_number", "is_insured", "insurance_wage", "employment_status", "pension_date",
            "email", "phone", "address", "branch", "branch_name",
            "department", "department_name", "position", "position_name", "manager",
            "contract_type", "hire_date", "contract_end_date", "termination_date",
            "status", "basic_salary", "currency", "currency_code", "payment_method",
            "bank_name", "bank_account", "cost_center", "notes", "created_at", "updated_at",
            "change_reason", "effective_date",
        )
        read_only_fields = ("created_at", "updated_at")
        extra_kwargs = {"currency": {"required": False}}

    change_reason = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=2000)
    effective_date = serializers.DateField(write_only=True, required=False)

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        company = attrs.get("company", getattr(self.instance, "company", None))
        currency = attrs.get("currency", getattr(self.instance, "currency", None))
        if company and currency is None:
            currency = company.base_currency
            attrs["currency"] = currency
        if company and currency and currency.pk != company.base_currency_id:
            raise serializers.ValidationError({"currency": "عملة راتب الموظف يجب أن تطابق العملة الأساسية للشركة."})
        employee_user = attrs.get("user")
        employee_membership = None
        if "user" in attrs and employee_user and company:
            employee_membership = CompanyMembership.objects.filter(
                user=employee_user, company=company, is_active=True,
                role=CompanyMembership.Role.EMPLOYEE,
            ).first()
            if not employee_membership:
                raise serializers.ValidationError({"user": "اربط حسابًا له عضوية نشطة بدور موظف في نفس الشركة."})
            linked_profiles = Employee.objects.filter(company=company, user=employee_user)
            if self.instance:
                linked_profiles = linked_profiles.exclude(pk=self.instance.pk)
            if linked_profiles.exists():
                raise serializers.ValidationError({"user": "حساب الدخول مرتبط بالفعل بملف موظف آخر في الشركة."})
        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        if branch and company and branch.company_id != company.pk:
            raise serializers.ValidationError({"branch": "الفرع لا يتبع الشركة المحددة."})
        for field in ("department", "position", "manager", "cost_center"):
            value = attrs.get(field, getattr(self.instance, field, None))
            if value and company and value.company_id != company.pk:
                raise serializers.ValidationError({field: "القيمة المحددة لا تتبع الشركة."})

        national_id = attrs.get("national_id", getattr(self.instance, "national_id", ""))
        if national_id and company and company.country == "EG" and (not national_id.isdigit() or len(national_id) != 14):
            raise serializers.ValidationError({"national_id": "الرقم القومي المصري يجب أن يتكون من 14 رقمًا."})
        if national_id and company:
            duplicate = Employee.objects.filter(company=company, national_id_hash=sensitive_value_hash(national_id))
            if self.instance:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise serializers.ValidationError({"national_id": "الرقم القومي مسجل بالفعل لموظف آخر في نفس الشركة."})

        employment_status = attrs.get(
            "employment_status", getattr(self.instance, "employment_status", Employee.EmploymentStatus.PERMANENT),
        )
        pension_date = attrs.get("pension_date", getattr(self.instance, "pension_date", None))
        termination_date = attrs.get("termination_date", getattr(self.instance, "termination_date", None))
        if employment_status == Employee.EmploymentStatus.RETIRED and not pension_date and (
            not self.instance or "employment_status" in attrs
        ):
            raise serializers.ValidationError({"pension_date": "أدخل تاريخ الإحالة للمعاش."})
        if employment_status == Employee.EmploymentStatus.RESIGNED and not termination_date and (
            not self.instance or "employment_status" in attrs
        ):
            raise serializers.ValidationError({"termination_date": "أدخل تاريخ انتهاء الخدمة عند اختيار الاستقالة."})
        hire_date = attrs.get("hire_date", getattr(self.instance, "hire_date", None))
        if termination_date and hire_date and termination_date < hire_date:
            raise serializers.ValidationError({"termination_date": "تاريخ انتهاء الخدمة يسبق تاريخ التعيين."})
        if pension_date and hire_date and pension_date < hire_date:
            raise serializers.ValidationError({"pension_date": "تاريخ الإحالة للمعاش يسبق تاريخ التعيين."})
        birth_date = attrs.get("birth_date", getattr(self.instance, "birth_date", None))
        if birth_date and birth_date >= date.today():
            raise serializers.ValidationError({"birth_date": "تاريخ الميلاد يجب أن يكون في الماضي."})
        if birth_date and hire_date and birth_date >= hire_date:
            raise serializers.ValidationError({"birth_date": "تاريخ الميلاد يجب أن يسبق تاريخ التعيين."})
        insured = attrs.get("is_insured", getattr(self.instance, "is_insured", False))
        insurance_wage = attrs.get("insurance_wage", getattr(self.instance, "insurance_wage", Decimal("0")))
        if insurance_wage < 0:
            raise serializers.ValidationError({"insurance_wage": "الأجر التأميني لا يمكن أن يكون سالبًا."})
        if insured and insurance_wage <= 0:
            raise serializers.ValidationError({"insurance_wage": "أدخل الأجر التأميني للموظف الخاضع للتأمينات."})
        if employment_status == Employee.EmploymentStatus.RETIRED and pension_date:
            if not birth_date:
                raise serializers.ValidationError({"birth_date": "تاريخ الميلاد مطلوب للتحقق من سن الإحالة للمعاش."})
            rules = PayrollRuleSet.objects.filter(
                company_id=company.pk, is_active=True, effective_from__lte=pension_date,
            ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=pension_date)).order_by("-effective_from")
            applicable_rule = rules.first()
            retirement_age = applicable_rule.retirement_age if applicable_rule else 60
            age = pension_date.year - birth_date.year - ((pension_date.month, pension_date.day) < (birth_date.month, birth_date.day))
            if age < retirement_age:
                raise serializers.ValidationError({
                    "pension_date": f"لا يمكن تسجيل الإحالة للمعاش قبل بلوغ سن التقاعد المعتمد ({retirement_age} سنة)."
                })
        return attrs

    @staticmethod
    def _synchronize_employment_status(validated_data, instance=None):
        """Keep the payroll operational status aligned when the user changes the employment position."""
        employment_status = validated_data.get("employment_status")
        if employment_status is None:
            return
        mapping = {
            Employee.EmploymentStatus.PERMANENT: Employee.Status.ACTIVE,
            Employee.EmploymentStatus.COMPREHENSIVE_REWARD: Employee.Status.ACTIVE,
            Employee.EmploymentStatus.UNPAID_LEAVE: Employee.Status.UNPAID_LEAVE,
            Employee.EmploymentStatus.RESIGNED: Employee.Status.RESIGNED,
            Employee.EmploymentStatus.RETIRED: Employee.Status.RETIRED,
        }
        validated_data["status"] = mapping[employment_status]
        if employment_status == Employee.EmploymentStatus.RETIRED:
            validated_data["termination_date"] = validated_data.get(
                "pension_date", getattr(instance, "pension_date", None),
            )
        elif employment_status in (
            Employee.EmploymentStatus.PERMANENT,
            Employee.EmploymentStatus.COMPREHENSIVE_REWARD,
            Employee.EmploymentStatus.UNPAID_LEAVE,
        ):
            validated_data["termination_date"] = None

    def create(self, validated_data):
        self._synchronize_employment_status(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        """Save employee changes and append an immutable event for material job changes."""
        from django.db import transaction

        change_reason = validated_data.pop("change_reason", "")
        effective_date = validated_data.pop("effective_date", None)
        tracked_fields = ("branch", "department", "position", "status", "employment_status")
        previous = {
            field: getattr(instance, f"{field}_id", None) if field in ("branch", "department", "position")
            else getattr(instance, field)
            for field in tracked_fields
        }
        self._synchronize_employment_status(validated_data, instance)
        with transaction.atomic():
            updated = super().update(instance, validated_data)
            changed = [
                field for field in tracked_fields
                if previous[field] != (
                    getattr(updated, f"{field}_id", None) if field in ("branch", "department", "position")
                    else getattr(updated, field)
                )
            ]
            if changed:
                if not change_reason.strip():
                    raise serializers.ValidationError({
                        "change_reason": "سبب التغيير مطلوب عند تعديل الحالة أو الفرع أو الإدارة أو المسمى الوظيفي."
                    })
                event_type = (
                    EmployeeEmploymentEvent.EventType.STATUS_CHANGE
                    if "status" in changed or "employment_status" in changed
                    else EmployeeEmploymentEvent.EventType.TRANSFER
                    if "branch" in changed or "department" in changed
                    else EmployeeEmploymentEvent.EventType.PROMOTION
                )
                request = self.context.get("request")
                actor = getattr(request, "user", None)
                EmployeeEmploymentEvent.objects.create(
                    employee=updated,
                    event_type=event_type,
                    effective_date=effective_date or timezone.localdate(),
                    previous_branch_id=previous["branch"],
                    new_branch=updated.branch,
                    previous_department_id=previous["department"],
                    new_department=updated.department,
                    previous_position_id=previous["position"],
                    new_position=updated.position,
                    previous_status=previous["status"],
                    new_status=updated.status,
                    reason=change_reason.strip(),
                    created_by=actor if getattr(actor, "is_authenticated", False) else None,
                )
            return updated


class EmployeeBonusRunSerializer(serializers.ModelSerializer):
    component_name = serializers.CharField(source="component.name_ar", read_only=True)
    lines = serializers.SerializerMethodField()

    class Meta:
        model = EmployeeBonusRun
        fields = (
            "id", "company", "number", "component", "component_name", "effective_date",
            "scope", "department", "employee_ids", "excluded_employee_ids", "status",
            "reason", "notes", "payroll_cycle", "created_by", "approved_by", "approved_at",
            "created_at", "updated_at", "lines",
        )
        read_only_fields = (
            "number", "status", "payroll_cycle", "created_by", "approved_by",
            "approved_at", "created_at", "updated_at", "lines",
        )

    def get_lines(self, obj):
        return [{
            "id": line.pk,
            "employee_id": line.employee_id,
            "employee_code": line.employee.code,
            "employee_name": line.employee.full_name_ar,
            "department": line.employee.department.name_ar if line.employee.department_id else "",
            "currency": line.currency_code_snapshot,
            "basic_salary_snapshot": str(line.basic_salary_snapshot),
            "amount": str(line.amount),
            "calculation": line.calculation_snapshot,
        } for line in obj.lines.all()]

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        component = attrs.get("component", getattr(self.instance, "component", None))
        scope = attrs.get("scope", getattr(self.instance, "scope", EmployeeBonusRun.Scope.ALL))
        department = attrs.get("department", getattr(self.instance, "department", None))
        employee_ids = attrs.get("employee_ids", getattr(self.instance, "employee_ids", []))
        excluded_ids = attrs.get("excluded_employee_ids", getattr(self.instance, "excluded_employee_ids", []))
        if company and component and (
            component.company_id != company.pk or not component.is_active or not component.is_bonus
            or component.kind != PayrollComponent.Kind.EARNING
        ):
            raise serializers.ValidationError({"component": "اختر تعريف مكافأة نشطًا تابعًا لنفس الشركة."})
        if department and company and department.company_id != company.pk:
            raise serializers.ValidationError({"department": "القسم يجب أن يتبع نفس الشركة."})
        if scope == EmployeeBonusRun.Scope.DEPARTMENT and not department:
            raise serializers.ValidationError({"department": "حدد القسم المستهدف."})
        if scope == EmployeeBonusRun.Scope.SELECTED and not employee_ids:
            raise serializers.ValidationError({"employee_ids": "حدد موظفًا واحدًا على الأقل."})
        ids = set(employee_ids or []) | set(excluded_ids or [])
        if company and ids and Employee.objects.filter(company=company, pk__in=ids).count() != len(ids):
            raise serializers.ValidationError({"employee_ids": "كل الموظفين المحددين يجب أن يتبعوا نفس الشركة."})
        return attrs


class PayrollComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollComponent
        fields = "__all__"

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        if self.instance and self.instance.is_bonus and self.instance.bonus_runs.exists():
            if set(attrs) - {"is_active"}:
                raise serializers.ValidationError(
                    "تعريف المكافأة الذي استُخدم في دفعات سابقة لا يُعدل حفاظًا على السجل التاريخي؛ أنشئ تعريفًا جديدًا عند تغيير طريقة الحساب أو القيمة."
                )
        company = attrs.get("company", getattr(self.instance, "company", None))
        for field in ("expense_account", "payable_account"):
            account = attrs.get(field, getattr(self.instance, field, None))
            if account and company and account.company_id != company.pk:
                raise serializers.ValidationError({field: "الحساب يجب أن يتبع نفس الشركة."})
        expense = attrs.get("expense_account", getattr(self.instance, "expense_account", None))
        payable = attrs.get("payable_account", getattr(self.instance, "payable_account", None))
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        method = attrs.get("method", getattr(self.instance, "method", None))
        is_bonus = attrs.get("is_bonus", getattr(self.instance, "is_bonus", False))
        default_value = attrs.get("default_value", getattr(self.instance, "default_value", Decimal("0")))
        if is_bonus and (
            kind != PayrollComponent.Kind.EARNING
            or method not in (PayrollComponent.Method.FIXED, PayrollComponent.Method.PERCENT_BASIC, PayrollComponent.Method.PER_DAY)
        ):
            raise serializers.ValidationError({"is_bonus": "المكافأة يجب أن تكون استحقاقًا بطريقة مبلغ ثابت أو نسبة من الأساسي أو عدد أيام."})
        if is_bonus and default_value <= 0:
            raise serializers.ValidationError({"default_value": "قيمة تعريف المكافأة يجب أن تكون أكبر من صفر."})
        if company and company.country == "SA" and method == PayrollComponent.Method.PROGRESSIVE_TAX:
            raise serializers.ValidationError({"method": "لا توجد ضريبة دخل على رواتب الموظفين في السعودية؛ لا تضف عنصر ضريبة شرائح."})
        if company and company.country == "SA" and attrs.get("affects_taxable_base", getattr(self.instance, "affects_taxable_base", False)):
            raise serializers.ValidationError({"affects_taxable_base": "وعاء ضريبة دخل المرتبات غير مطبق على رواتب الموظفين في السعودية."})
        if expense and expense.nature != "expense":
            raise serializers.ValidationError({"expense_account": "اختر حساب مصروفات."})
        if payable and payable.nature != "liability":
            raise serializers.ValidationError({"payable_account": "اختر حساب التزامات."})
        if method in (PayrollComponent.Method.EMPLOYEE_INSURANCE, PayrollComponent.Method.PROGRESSIVE_TAX) and kind != PayrollComponent.Kind.DEDUCTION:
            raise serializers.ValidationError({"kind": "التأمينات والضريبة الخاصة بالموظف يجب أن تكون استقطاعًا."})
        if method == PayrollComponent.Method.EMPLOYER_INSURANCE and kind != PayrollComponent.Kind.EMPLOYER_SHARE:
            raise serializers.ValidationError({"kind": "تأمينات صاحب العمل يجب أن تكون من نوع حصة صاحب العمل."})
        if kind == PayrollComponent.Kind.DEDUCTION and method not in (
            PayrollComponent.Method.EMPLOYEE_INSURANCE, PayrollComponent.Method.PROGRESSIVE_TAX
        ) and not payable:
            raise serializers.ValidationError({"payable_account": "اربط حساب الالتزام بهذا الاستقطاع قبل استخدامه."})
        if kind == PayrollComponent.Kind.EMPLOYER_SHARE and method != PayrollComponent.Method.EMPLOYER_INSURANCE and (not expense or not payable):
            raise serializers.ValidationError("حصة صاحب العمل المخصصة تحتاج حساب مصروف وحساب التزام.")
        return attrs


class EmployeeComponentSerializer(serializers.ModelSerializer):
    component_name = serializers.CharField(source="component.name_ar", read_only=True)

    class Meta:
        model = EmployeeComponent
        fields = "__all__"

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        component = attrs.get("component", getattr(self.instance, "component", None))
        start = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        end = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        value = attrs.get("value", getattr(self.instance, "value", None))
        if employee and component and employee.company_id != component.company_id:
            raise serializers.ValidationError("عنصر المرتب والموظف يجب أن يتبعا نفس الشركة.")
        if component and not component.is_active:
            raise serializers.ValidationError({"component": "لا يمكن ربط عنصر مرتبات موقوف."})
        if component and component.is_bonus:
            raise serializers.ValidationError({"component": "المكافآت تُدار من شاشة احتساب المكافآت ولا تُسجل كعنصر دوري للموظف."})
        if start and end and end < start:
            raise serializers.ValidationError({"effective_to": "تاريخ انتهاء السريان يسبق تاريخ بدايته."})
        if value is not None and value < 0:
            raise serializers.ValidationError({"value": "قيمة عنصر المرتبات لا يمكن أن تكون سالبة."})
        if employee and component and start:
            overlapping = EmployeeComponent.objects.filter(
                employee=employee, component=component, is_active=True,
            )
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            overlapping = overlapping.filter(
                Q(effective_to__isnull=True) | Q(effective_to__gte=start)
            )
            if end:
                overlapping = overlapping.filter(effective_from__lte=end)
            if overlapping.exists():
                raise serializers.ValidationError(
                    {"effective_from": "توجد فترة سريان متداخلة لنفس عنصر المرتبات على هذا الموظف."}
                )
        return attrs


class AttendanceRecordSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    entered_by_name = EmployeeActorNameField(source="entered_by", read_only=True, allow_null=True)

    class Meta:
        model = AttendanceRecord
        fields = "__all__"
        read_only_fields = ("entered_by", "entered_by_name")

    def validate(self, attrs):
        """امنع بقاء ساعات عمل أو إضافي عند تحويل سجل الحضور إلى غياب أو إجازة."""
        status = attrs.get("status", getattr(self.instance, "status", AttendanceRecord.Status.PRESENT))
        worked_hours = attrs.get("worked_hours", getattr(self.instance, "worked_hours", Decimal("0")))
        overtime_hours = attrs.get("overtime_hours", getattr(self.instance, "overtime_hours", Decimal("0")))
        if worked_hours < 0 or overtime_hours < 0:
            raise serializers.ValidationError("ساعات العمل والإضافي لا يمكن أن تكون سالبة.")
        if status != AttendanceRecord.Status.PRESENT:
            attrs.update({
                "worked_hours": Decimal("0"),
                "overtime_hours": Decimal("0"),
                "friday_worked": False,
                "late_minutes": 0,
            })
        return attrs


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    created_by_name = EmployeeActorNameField(source="created_by", read_only=True, allow_null=True)
    approved_by_name = EmployeeActorNameField(source="approved_by", read_only=True, allow_null=True)

    class Meta:
        model = LeaveRequest
        fields = "__all__"
        read_only_fields = ("status", "created_by", "created_by_name", "approved_by", "approved_by_name", "approved_at", "created_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end_date = attrs.get("end_date", getattr(self.instance, "end_date", None))
        days = attrs.get("days", getattr(self.instance, "days", Decimal("0")))
        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError({"end_date": "تاريخ نهاية الإجازة يسبق تاريخ بدايتها."})
        if days <= 0:
            raise serializers.ValidationError({"days": "عدد أيام الإجازة يجب أن يكون أكبر من صفر."})
        if start_date and end_date:
            calendar_days = Decimal((end_date - start_date).days + 1)
            if days > calendar_days:
                raise serializers.ValidationError({"days": "عدد أيام الإجازة لا يمكن أن يتجاوز عدد الأيام في الفترة المحددة."})
        if employee and start_date and start_date < employee.hire_date:
            raise serializers.ValidationError({"start_date": "لا يمكن تسجيل إجازة قبل تاريخ تعيين الموظف."})
        if employee and employee.termination_date and end_date and end_date > employee.termination_date:
            raise serializers.ValidationError({"end_date": "لا يمكن تسجيل إجازة بعد تاريخ انتهاء خدمة الموظف."})
        if kind == LeaveRequest.Kind.ANNUAL and start_date and end_date and start_date.year != end_date.year:
            raise serializers.ValidationError({
                "end_date": "قسّم الإجازة السنوية التي تعبر نهاية السنة إلى طلبين حتى يُحسب رصيد كل سنة بدقة."
            })
        if employee and start_date and end_date:
            overlapping = LeaveRequest.objects.filter(
                employee=employee,
                status__in=(LeaveRequest.Status.PENDING, LeaveRequest.Status.APPROVED),
                start_date__lte=end_date,
                end_date__gte=start_date,
            )
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            if overlapping.exists():
                raise serializers.ValidationError({
                    "start_date": "توجد إجازة معلقة أو معتمدة للموظف تتداخل مع الفترة المحددة."
                })
        return attrs


class EmployeeLeaveBalanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    used_days = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    available_days = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = EmployeeLeaveBalance
        fields = "__all__"
        read_only_fields = ("used_days", "available_days", "updated_by", "updated_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        kind = attrs.get("kind", getattr(self.instance, "kind", LeaveRequest.Kind.ANNUAL))
        year = attrs.get("year", getattr(self.instance, "year", None))
        opening = attrs.get("opening_days", getattr(self.instance, "opening_days", 0))
        accrued = attrs.get("accrued_days", getattr(self.instance, "accrued_days", 0))
        carryover = attrs.get("carryover_days", getattr(self.instance, "carryover_days", 0))
        adjustment = attrs.get("adjustment_days", getattr(self.instance, "adjustment_days", 0))
        if min(opening, accrued, carryover) < 0:
            raise serializers.ValidationError("رصيد أول المدة والاستحقاق والترحيل لا يمكن أن يكون سالبًا.")
        notes = attrs.get("notes", getattr(self.instance, "notes", ""))
        if adjustment != 0 and not (notes or "").strip():
            raise serializers.ValidationError({"notes": "سبب تسوية رصيد الإجازة مطلوب."})
        if employee and year:
            used = LeaveRequest.objects.filter(
                employee=employee, kind=kind, status=LeaveRequest.Status.APPROVED,
                start_date__year=year,
            ).aggregate(total=Sum("days"))["total"] or Decimal("0")
            if opening + accrued + carryover + adjustment - used < 0:
                raise serializers.ValidationError("الرصيد المتاح لا يمكن أن يصبح سالبًا بعد احتساب الإجازات المعتمدة.")
        if employee and year and EmployeeLeaveBalance.objects.filter(
            employee=employee, kind=kind, year=year
        ).exclude(pk=self.instance.pk if self.instance else None).exists():
            raise serializers.ValidationError({"year": "يوجد رصيد مسجل بالفعل لهذا الموظف والنوع والسنة."})
        return attrs


class EmployeeBusinessTripSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    currency_code = serializers.CharField(source="currency.code", read_only=True)
    per_diem_total = serializers.DecimalField(max_digits=20, decimal_places=4, read_only=True)
    expected_total = serializers.DecimalField(max_digits=20, decimal_places=4, read_only=True)
    settlement_difference = serializers.DecimalField(max_digits=20, decimal_places=4, read_only=True, allow_null=True)
    expected_total_base = serializers.DecimalField(max_digits=24, decimal_places=8, read_only=True)
    advance_amount_base = serializers.DecimalField(max_digits=24, decimal_places=8, read_only=True)
    actual_expenses_base = serializers.DecimalField(max_digits=24, decimal_places=8, read_only=True, allow_null=True)
    settlement_difference_base = serializers.DecimalField(max_digits=24, decimal_places=8, read_only=True, allow_null=True)
    advance_transaction_id = serializers.IntegerField(read_only=True, allow_null=True)
    advance_transaction_status = serializers.CharField(source="advance_transaction.status", read_only=True, allow_null=True)
    advance_journal_number = serializers.CharField(source="advance_transaction.journal_entry.entry_number", read_only=True, allow_null=True)
    settlement_journal_number = serializers.CharField(source="settlement_journal_entry.entry_number", read_only=True, allow_null=True)
    settlement_cash_transaction_id = serializers.IntegerField(read_only=True, allow_null=True)
    settlement_cash_transaction_status = serializers.CharField(source="settlement_cash_transaction.status", read_only=True, allow_null=True)
    settlement_cash_transaction_kind = serializers.CharField(source="settlement_cash_transaction.kind", read_only=True, allow_null=True)

    class Meta:
        model = EmployeeBusinessTrip
        fields = "__all__"
        read_only_fields = (
            "status", "actual_expenses", "settlement_note", "settlement_date",
            "advance_receivable_account", "advance_transaction",
            "settlement_expense_account", "settlement_payable_account", "settlement_journal_entry",
            "settlement_cash_transaction",
            "created_by", "decided_by", "decided_at", "settled_by",
            "created_at", "updated_at",
        )

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        currency = attrs.get("currency", getattr(self.instance, "currency", None))
        start_date = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end_date = attrs.get("end_date", getattr(self.instance, "end_date", None))
        exchange_rate = attrs.get("exchange_rate", getattr(self.instance, "exchange_rate", 1))
        if currency and not currency.is_active:
            raise serializers.ValidationError({"currency": "لا يمكن استخدام عملة غير نشطة في مأمورية جديدة."})
        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError({"end_date": "تاريخ نهاية المأمورية يسبق تاريخ بدايتها."})
        if exchange_rate <= 0:
            raise serializers.ValidationError({"exchange_rate": "سعر الصرف يجب أن يكون أكبر من صفر."})
        per_diem_days = attrs.get("per_diem_days", getattr(self.instance, "per_diem_days", Decimal("0")))
        if start_date and end_date and per_diem_days > Decimal((end_date - start_date).days + 1):
            raise serializers.ValidationError({"per_diem_days": "عدد أيام البدل لا يمكن أن يتجاوز مدة المأمورية."})
        exchange_rate_date = attrs.get(
            "exchange_rate_date", getattr(self.instance, "exchange_rate_date", None),
        )
        if employee and currency:
            if currency.pk == employee.company.base_currency_id:
                if exchange_rate != Decimal("1"):
                    raise serializers.ValidationError({"exchange_rate": "سعر صرف العملة الأساسية يجب أن يساوي 1."})
            else:
                from companies.models import ExchangeRate
                if exchange_rate_date and start_date and exchange_rate_date > start_date:
                    raise serializers.ValidationError({"exchange_rate_date": "تاريخ سعر الصرف لا يجوز أن يتجاوز تاريخ بداية المأمورية."})
                if not exchange_rate_date or not ExchangeRate.objects.filter(
                    company_id=employee.company_id, currency_id=currency.pk,
                    rate_date=exchange_rate_date, rate=exchange_rate,
                ).exists():
                    raise serializers.ValidationError({"exchange_rate": "سعر العملة الأجنبية يجب أن يطابق سعرًا معتمدًا مسجلًا للشركة وتاريخ السعر."})
        for field in ("per_diem_rate", "per_diem_days", "expected_expenses", "advance_amount"):
            value = attrs.get(field, getattr(self.instance, field, 0) if self.instance else 0)
            if value < 0:
                raise serializers.ValidationError({field: "القيمة لا يمكن أن تكون سالبة."})
        return attrs


class EmployeeLoanSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)

    class Meta:
        model = EmployeeLoan
        fields = "__all__"
        read_only_fields = ("status", "outstanding_balance", "disbursement_transaction", "disbursed_at", "disbursed_by")

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        principal = attrs.get("principal", getattr(self.instance, "principal", 0))
        balance = attrs.get("outstanding_balance", getattr(self.instance, "outstanding_balance", principal))
        installments = attrs.get("installment_count", getattr(self.instance, "installment_count", 0))
        installment_amount = attrs.get("installment_amount", getattr(self.instance, "installment_amount", 0))
        if principal <= 0 or installments <= 0 or installment_amount <= 0 or balance < 0 or balance > principal:
            raise serializers.ValidationError("راجع مبلغ السلفة والأقساط والرصيد المتبقي.")
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        account = attrs.get("receivable_account", getattr(self.instance, "receivable_account", None))
        if account and employee and account.company_id != employee.company_id:
            raise serializers.ValidationError({"receivable_account": "حساب السلفة يجب أن يتبع نفس الشركة."})
        if not account:
            raise serializers.ValidationError({"receivable_account": "يجب تحديد حساب أصل لذمم الموظفين قبل إنشاء السلفة."})
        if account.nature != "asset" or not account.is_active or account.is_group or not account.allow_posting:
            raise serializers.ValidationError({"receivable_account": "اختر حساب أصل تفصيليًا نشطًا وقابلًا للترحيل."})
        return attrs


class PayrollRuleSetSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollRuleSet
        fields = "__all__"

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        company = attrs.get("company", getattr(self.instance, "company", None))
        country = attrs.get("country", getattr(self.instance, "country", None))
        if company and country and company.country != country:
            raise serializers.ValidationError({"country": "بلد مجموعة القواعد يجب أن يطابق بلد الشركة."})

        retirement_age = attrs.get("retirement_age", getattr(self.instance, "retirement_age", 60))
        if retirement_age not in (60, 61):
            raise serializers.ValidationError({"retirement_age": "سن التقاعد المسموح به 60 أو 61 سنة فقط."})

        configuration = attrs.get("configuration", getattr(self.instance, "configuration", {}))
        if not isinstance(configuration, dict):
            raise serializers.ValidationError({"configuration": "إعدادات المرتبات يجب أن تكون كائن إعدادات صحيحًا."})
        if country == "SA" and configuration.get("tax"):
            raise serializers.ValidationError({"configuration": "السعودية لا تطبق ضريبة دخل على رواتب الموظفين؛ أدخل إعدادات التأمينات GOSI فقط."})

        if self.instance and self.instance.payrollcycle_set.exists():
            protected = ("company", "country", "name", "effective_from", "configuration", "retirement_age")
            changed = [
                field for field in protected
                if field in attrs and getattr(self.instance, field if field != "company" else "company_id")
                != (attrs[field].pk if field == "company" else attrs[field])
            ]
            if changed:
                raise serializers.ValidationError({
                    "configuration": "مجموعة القواعد مرتبطة بدورة مرتبات؛ لا يمكن تعديل إعداداتها. أنشئ إصدارًا جديدًا بتاريخ سريان جديد."
                })
            if "effective_to" in attrs and attrs["effective_to"] != self.instance.effective_to:
                new_end = attrs["effective_to"]
                if new_end is None or (self.instance.effective_to and new_end > self.instance.effective_to):
                    raise serializers.ValidationError({"effective_to": "يمكن إغلاق فترة القواعد أو تقصيرها فقط."})
                if self.instance.payrollcycle_set.filter(period_end__gt=new_end).exists():
                    raise serializers.ValidationError({"effective_to": "توجد دورة مرتبات بعد تاريخ الإغلاق المقترح؛ لا يمكن تغييرها بأثر رجعي."})

        if company and country and attrs.get("is_active", getattr(self.instance, "is_active", True)):
            overlapping = PayrollRuleSet.objects.filter(
                company=company, country=country, is_active=True,
                effective_from__lte=attrs.get("effective_to", getattr(self.instance, "effective_to", None)) or date.max,
            ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=attrs.get("effective_from", getattr(self.instance, "effective_from", None))))
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            if overlapping.exists():
                previous_versions = list(overlapping)
                closable = [
                    item for item in previous_versions
                    if item.effective_to is None and item.effective_from < attrs.get("effective_from", getattr(self.instance, "effective_from", None))
                ]
                if len(previous_versions) != 1 or len(closable) != 1:
                    raise serializers.ValidationError({"effective_from": "فترة السريان تتداخل مع مجموعة قواعد أخرى؛ يجب أن يبدأ الإصدار الجديد بعد الإصدار السابق."})
                previous = closable[0]
                close_date = attrs.get("effective_from", getattr(self.instance, "effective_from", None)) - date.resolution
                if previous.payrollcycle_set.filter(period_end__gt=close_date).exists():
                    raise serializers.ValidationError({"effective_from": "توجد دورة مرتبات تمتد إلى تاريخ الإصدار الجديد؛ لا يمكن تغيير قواعدها بأثر رجعي."})
        def numeric(value, field, *, minimum=None, maximum=None):
            """تنفيذ وظيفة numeric ضمن بيانات الوحدة مع تطبيق قواعد التحقق الخاصة بها."""
            try:
                number = Decimal(str(value))
            except (InvalidOperation, TypeError, ValueError):
                raise serializers.ValidationError({"configuration": f"القيمة {field} يجب أن تكون رقمًا صحيحًا."}) from None
            if not number.is_finite() or (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
                raise serializers.ValidationError({"configuration": f"القيمة {field} خارج النطاق المسموح."})
            return number

        divisor = configuration.get("monthly_daily_divisor")
        if divisor is not None:
            numeric(divisor, "monthly_daily_divisor", minimum=Decimal("0.0001"))

        insurance = configuration.get("insurance", {})
        if insurance is not None:
            if not isinstance(insurance, dict):
                raise serializers.ValidationError({"configuration": "قسم insurance يجب أن يكون كائنًا."})
            min_base = numeric(insurance["min_base"], "insurance.min_base", minimum=Decimal("0")) if "min_base" in insurance else None
            max_base = numeric(insurance["max_base"], "insurance.max_base", minimum=Decimal("0")) if "max_base" in insurance else None
            if min_base is not None and max_base is not None and min_base > max_base:
                raise serializers.ValidationError({"configuration": "حد التأمين الأدنى لا يمكن أن يتجاوز الحد الأعلى."})
            for key in ("employee_rate", "employer_rate"):
                if key in insurance:
                    numeric(insurance[key], f"insurance.{key}", minimum=Decimal("0"), maximum=Decimal("100"))

        tax = configuration.get("tax", {})
        if tax is not None:
            if not isinstance(tax, dict):
                raise serializers.ValidationError({"configuration": "قسم tax يجب أن يكون كائنًا."})
            if "annual_personal_exemption" in tax:
                numeric(tax["annual_personal_exemption"], "tax.annual_personal_exemption", minimum=Decimal("0"))
            if "annual_bracket_groups" in tax:
                groups = tax["annual_bracket_groups"]
                if not isinstance(groups, list) or not groups:
                    raise serializers.ValidationError({"configuration": "مجموعات شرائح الضريبة يجب أن تكون قائمة غير فارغة."})
                previous_income_max = Decimal("0")
                for group_index, group in enumerate(groups):
                    if not isinstance(group, dict) or "brackets" not in group or not isinstance(group["brackets"], list) or not group["brackets"]:
                        raise serializers.ValidationError({"configuration": f"مجموعة الشرائح رقم {group_index + 1} غير مكتملة."})
                    income_max = group.get("income_max")
                    if income_max not in (None, ""):
                        income_limit = numeric(income_max, f"tax.annual_bracket_groups[{group_index}].income_max", minimum=Decimal("0.0001"))
                        if income_limit <= previous_income_max:
                            raise serializers.ValidationError({"configuration": "حدود اختيار مجموعات شرائح الضريبة يجب أن تكون تصاعدية."})
                        previous_income_max = income_limit
                    elif group_index != len(groups) - 1:
                        raise serializers.ValidationError({"configuration": "مجموعة الدخل المفتوحة يجب أن تكون الأخيرة."})
            if "annual_brackets" in tax:
                brackets = tax["annual_brackets"]
                if not isinstance(brackets, list) or not brackets:
                    raise serializers.ValidationError({"configuration": "شرائح الضريبة يجب أن تكون قائمة غير فارغة."})
                previous_limit = Decimal("0")
                for index, bracket in enumerate(brackets):
                    if not isinstance(bracket, dict) or "rate" not in bracket or "up_to" not in bracket:
                        raise serializers.ValidationError({"configuration": f"شريحة الضريبة رقم {index + 1} غير مكتملة."})
                    numeric(bracket["rate"], f"tax.annual_brackets[{index}].rate", minimum=Decimal("0"), maximum=Decimal("100"))
                    upper = bracket["up_to"]
                    if upper is None:
                        if index != len(brackets) - 1:
                            raise serializers.ValidationError({"configuration": "الشريحة المفتوحة يجب أن تكون آخر شريحة."})
                    else:
                        limit = numeric(upper, f"tax.annual_brackets[{index}].up_to", minimum=Decimal("0.0001"))
                        if limit <= previous_limit:
                            raise serializers.ValidationError({"configuration": "حدود شرائح الضريبة يجب أن تكون تصاعدية."})
                        previous_limit = limit
        return attrs


class PayrollCycleSerializer(serializers.ModelSerializer):
    results_count = serializers.IntegerField(source="results.count", read_only=True)
    created_by_name = EmployeeActorNameField(source="created_by", read_only=True, allow_null=True)
    calculated_by_name = EmployeeActorNameField(source="calculated_by", read_only=True, allow_null=True)
    reviewed_by_name = EmployeeActorNameField(source="reviewed_by", read_only=True, allow_null=True)
    approved_by_name = EmployeeActorNameField(source="approved_by", read_only=True, allow_null=True)
    posted_by_name = EmployeeActorNameField(source="posted_by", read_only=True, allow_null=True)
    payment_prepared_by_name = EmployeeActorNameField(source="payment_prepared_by", read_only=True, allow_null=True)
    paid_by_name = EmployeeActorNameField(source="paid_by", read_only=True, allow_null=True)

    class Meta:
        model = PayrollCycle
        fields = (
            "id", "company", "period_start", "period_end", "payment_date", "status",
            "rule_set", "created_by", "created_by_name",
            "calculated_by", "calculated_by_name", "calculated_at",
            "reviewed_by", "reviewed_by_name", "reviewed_at",
            "approved_by", "approved_by_name", "approved_at",
            "posted_by", "posted_by_name", "posted_at",
            "payment_prepared_by", "payment_prepared_by_name", "payment_prepared_at",
            "paid_by", "paid_by_name", "paid_at", "journal_entry",
            "results_count", "created_at", "updated_at",
        )
        read_only_fields = (
            "status", "created_by", "created_by_name",
            "calculated_by", "calculated_by_name", "calculated_at",
            "reviewed_by", "reviewed_by_name", "reviewed_at",
            "approved_by", "approved_by_name", "approved_at",
            "posted_by", "posted_by_name", "posted_at",
            "payment_prepared_by", "payment_prepared_by_name", "payment_prepared_at",
            "paid_by", "paid_by_name", "paid_at", "journal_entry",
        )

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        start = attrs.get("period_start", getattr(self.instance, "period_start", None))
        end = attrs.get("period_end", getattr(self.instance, "period_end", None))
        payment = attrs.get("payment_date", getattr(self.instance, "payment_date", None))
        if start and end and end < start:
            raise serializers.ValidationError({"period_end": "نهاية الفترة تسبق بدايتها."})
        if start and payment and payment < start:
            raise serializers.ValidationError({"payment_date": "تاريخ الصرف لا يمكن أن يسبق بداية الفترة."})
        company = attrs.get("company", getattr(self.instance, "company", None))
        rule_set = attrs.get("rule_set", getattr(self.instance, "rule_set", None))
        if company and rule_set and rule_set.company_id != company.pk:
            raise serializers.ValidationError({"rule_set": "مجموعة القواعد يجب أن تتبع نفس الشركة."})
        if company and start and end:
            overlapping = PayrollCycle.objects.filter(company=company, period_start__lte=end, period_end__gte=start)
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            if overlapping.exists():
                raise serializers.ValidationError("توجد دورة مرتبات أخرى تتداخل مع هذه الفترة.")
        if self.instance and self.instance.status in ("approved", "posted", "paid"):
            raise serializers.ValidationError("الدورة المعتمدة أو المرحلة أو المصروفة غير قابلة للتعديل.")
        return attrs


class PayrollResultSerializer(serializers.ModelSerializer):
    employee_code = serializers.CharField(source="employee.code", read_only=True)
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    displayed_earnings_total = serializers.DecimalField(max_digits=18, decimal_places=4, read_only=True)
    displayed_deductions_total = serializers.DecimalField(max_digits=18, decimal_places=4, read_only=True)
    lines = serializers.SerializerMethodField()

    class Meta:
        model = PayrollResult
        fields = (
            "id", "employee", "employee_code", "employee_name", "basic_salary_snapshot",
            "earnings_total", "employee_deductions_total", "employer_share_total",
            "employer_share_display_addition", "employer_share_display_offset",
            "displayed_earnings_total", "displayed_deductions_total", "net_pay",
            "company_cost", "calculation_snapshot", "manual_adjustment_reason", "lines",
        )

    def get_lines(self, obj):
        """تجهيز قيمة محسوبة أو بيانات مرتبطة لعرضها بأمان في الواجهة."""
        return [{
            "code": line.code_snapshot, "name": line.name_snapshot,
            "kind": line.kind_snapshot, "amount": str(line.amount),
            "display_only": line.display_only, "calculation": line.calculation_snapshot,
        } for line in obj.lines.all()]

class EmployeeSalaryHistorySerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    changed_by_name = EmployeeActorNameField(source="changed_by", read_only=True, allow_null=True)

    class Meta:
        model = EmployeeSalaryHistory
        fields = "__all__"
        read_only_fields = ("previous_salary", "changed_by", "changed_by_name", "created_at")

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        effective_date = attrs.get("effective_date", getattr(self.instance, "effective_date", None))
        new_salary = attrs.get("new_salary", getattr(self.instance, "new_salary", None))
        if employee and effective_date and effective_date < employee.hire_date:
            raise serializers.ValidationError({"effective_date": "تاريخ سريان الراتب لا يمكن أن يسبق تاريخ التعيين."})
        if new_salary is not None and new_salary < 0:
            raise serializers.ValidationError({"new_salary": "الراتب الجديد لا يمكن أن يكون سالبًا."})
        if employee and effective_date:
            existing = EmployeeSalaryHistory.objects.filter(employee=employee, effective_date=effective_date)
            if self.instance:
                existing = existing.exclude(pk=self.instance.pk)
            if existing.exists():
                raise serializers.ValidationError({"effective_date": "يوجد تغيير راتب مسجل بالفعل في هذا التاريخ."})
        return attrs

class LoanInstallmentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="loan.employee.full_name_ar", read_only=True)
    loan_reference = serializers.CharField(source="loan.reference", read_only=True)

    class Meta:
        model = LoanInstallment
        fields = "__all__"
        read_only_fields = ("paid_amount", "paid_date", "status", "payroll_cycle")

    def validate(self, attrs):
        """التحقق من صحة البيانات والعلاقات المرتبطة قبل حفظ السجل."""
        loan = attrs.get("loan", getattr(self.instance, "loan", None))
        amount = attrs.get("amount", getattr(self.instance, "amount", 0))
        due_date = attrs.get("due_date", getattr(self.instance, "due_date", None))
        if loan and loan.status != "active":
            raise serializers.ValidationError({"loan": "لا يمكن إضافة قسط إلى سلفة غير سارية."})
        if loan and due_date and due_date < loan.issue_date:
            raise serializers.ValidationError({"due_date": "تاريخ القسط لا يمكن أن يسبق تاريخ السلفة."})
        if amount <= 0:
            raise serializers.ValidationError({"amount": "قيمة القسط يجب أن تكون موجبة."})
        if loan:
            from django.db.models import Sum
            existing = LoanInstallment.objects.filter(loan=loan)
            if self.instance:
                existing = existing.exclude(pk=self.instance.pk)
            scheduled_total = existing.aggregate(total=Sum("amount"))["total"] or Decimal("0")
            if scheduled_total + amount > loan.principal:
                raise serializers.ValidationError({"amount": "إجمالي الأقساط يتجاوز أصل السلفة."})
        return attrs


class EmployeeFamilyMemberSerializer(serializers.ModelSerializer):
    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        role = None
        if user and user.is_authenticated:
            role = CompanyMembership.objects.filter(
                user=user, company_id=instance.employee.company_id, is_active=True,
            ).values_list("role", flat=True).first()
        allowed = bool(
            user and user.is_authenticated and (
                instance.employee.user_id == user.pk
                or (instance.employee.manager_id and instance.employee.manager.user_id == user.pk)
                or user.has_perm("hr.view_sensitive_employee_data")
                or role in ("admin", "accountant", "hr_manager", "hr_officer", "hr_auditor")
            )
        )
        if not allowed and data.get("national_id"):
            data["national_id"] = "••••••••"
        return data

    class Meta:
        model = EmployeeFamilyMember
        fields = "__all__"
        read_only_fields = ("national_id_hash", "created_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        birth_date = attrs.get("birth_date", getattr(self.instance, "birth_date", None))
        from django.utils import timezone
        if birth_date and birth_date > timezone.localdate():
            raise serializers.ValidationError({"birth_date": "تاريخ الميلاد لا يمكن أن يكون في المستقبل."})
        national_id = attrs.get("national_id", getattr(self.instance, "national_id", ""))
        if national_id and employee and employee.company.country == "EG" and (
            not national_id.isdigit() or len(national_id) != 14
        ):
            raise serializers.ValidationError({"national_id": "الرقم القومي المصري يجب أن يتكون من 14 رقمًا."})
        if national_id and employee:
            duplicate = EmployeeFamilyMember.objects.filter(
                employee__company=employee.company, national_id_hash=sensitive_value_hash(national_id),
            )
            if self.instance:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                raise serializers.ValidationError({"national_id": "رقم الهوية مسجل بالفعل ضمن ملفات الأسرة في الشركة."})
            if Employee.objects.filter(company_id=employee.company_id, national_id_hash=sensitive_value_hash(national_id)).exists():
                raise serializers.ValidationError({"national_id": "رقم الهوية مسجل بالفعل كرقم قومي لأحد موظفي الشركة."})
        return attrs


class EmployeeDisciplinaryActionSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    created_by_name = EmployeeActorNameField(source="created_by", read_only=True, allow_null=True)
    decided_by_name = EmployeeActorNameField(source="decided_by", read_only=True, allow_null=True)

    class Meta:
        model = EmployeeDisciplinaryAction
        fields = "__all__"
        read_only_fields = ("status", "created_by", "created_by_name", "decided_by", "decided_by_name", "decided_at", "created_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        amount = attrs.get("deduction_amount", getattr(self.instance, "deduction_amount", 0))
        start = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        end = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        if start and end and end < start:
            raise serializers.ValidationError({"effective_to": "تاريخ نهاية الجزاء يسبق تاريخ بدايته."})
        if kind == EmployeeDisciplinaryAction.Kind.DEDUCTION and amount <= 0:
            raise serializers.ValidationError({"deduction_amount": "أدخل قيمة الخصم المعتمدة."})
        if kind != EmployeeDisciplinaryAction.Kind.DEDUCTION and amount:
            raise serializers.ValidationError({"deduction_amount": "قيمة الخصم تستخدم مع نوع الجزاء خصم فقط."})
        if employee and self.instance and employee.company_id != self.instance.employee.company_id:
            raise serializers.ValidationError({"employee": "لا يمكن نقل الجزاء إلى شركة أخرى."})
        return attrs


class EmployeeContractSerializer(serializers.ModelSerializer):
    created_by_name = EmployeeActorNameField(source="created_by", read_only=True, allow_null=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        company_id = getattr(getattr(self.instance, "employee", None), "company_id", None)
        if company_id is None and request:
            company_id = request.query_params.get("company")
        if company_id is None and hasattr(self, "initial_data"):
            employee_id = self.initial_data.get("employee")
            if employee_id:
                company_id = Employee.objects.filter(pk=employee_id).values_list("company_id", flat=True).first()
        role = None
        if user and user.is_authenticated and company_id:
            role = CompanyMembership.objects.filter(
                user=user, company_id=company_id, is_active=True,
            ).values_list("role", flat=True).first()
        self._can_view_contract_salary = bool(
            user and user.is_authenticated and (
                role in ("admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor")
                or (getattr(getattr(self.instance, "employee", None), "user_id", None) == user.pk)
            )
        )
        if not self._can_view_contract_salary and "basic_salary_snapshot" in self.fields:
            self.fields["basic_salary_snapshot"].read_only = True

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        can_view_salary = self._can_view_contract_salary or bool(
            user and user.is_authenticated and instance.employee.user_id == user.pk
        )
        if not can_view_salary:
            data.pop("basic_salary_snapshot", None)
        return data

    class Meta:
        model = EmployeeContract
        fields = "__all__"
        read_only_fields = ("created_by", "created_by_name", "created_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        currency = attrs.get("currency", getattr(self.instance, "currency", None))
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        salary = attrs.get("basic_salary_snapshot", getattr(self.instance, "basic_salary_snapshot", None))
        if employee and not self._can_view_contract_salary and self.instance is None and "basic_salary_snapshot" not in attrs:
            if employee.basic_salary <= 0:
                raise serializers.ValidationError({"employee": "يجب تحديد الراتب من مدير الموارد البشرية أو مسؤول الرواتب قبل إنشاء العقد."})
            attrs["basic_salary_snapshot"] = employee.basic_salary
            salary = employee.basic_salary
        if employee and currency and currency.pk != employee.currency_id:
            raise serializers.ValidationError({"currency": "عملة العقد يجب أن تطابق عملة الموظف."})
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "تاريخ نهاية العقد يسبق تاريخ بدايته."})
        if salary is not None and salary < 0:
            raise serializers.ValidationError({"basic_salary_snapshot": "راتب العقد لا يمكن أن يكون سالبًا."})
        return attrs


class EmployeeEmploymentEventSerializer(serializers.ModelSerializer):
    created_by_name = EmployeeActorNameField(source="created_by", read_only=True, allow_null=True)

    class Meta:
        model = EmployeeEmploymentEvent
        fields = "__all__"
        read_only_fields = ("created_by", "created_by_name", "created_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        if employee:
            for field in ("previous_branch", "new_branch", "previous_department", "new_department",
                          "previous_position", "new_position"):
                value = attrs.get(field, getattr(self.instance, field, None))
                if value and value.company_id != employee.company_id:
                    raise serializers.ValidationError({field: "القيمة المحددة يجب أن تتبع شركة الموظف."})
        if not (attrs.get("reason", getattr(self.instance, "reason", "")) or "").strip():
            raise serializers.ValidationError({"reason": "سبب الحركة الوظيفية مطلوب."})
        return attrs




class EndOfServiceRuleSetSerializer(serializers.ModelSerializer):
    class Meta:
        model = EndOfServiceRuleSet
        fields = "__all__"

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        start = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        end = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        multiplier = attrs.get("monthly_multiplier", getattr(self.instance, "monthly_multiplier", Decimal("1")))
        cap = attrs.get("max_service_months", getattr(self.instance, "max_service_months", 20))
        if multiplier <= 0 or cap < 1 or cap > 20:
            raise serializers.ValidationError("معامل الاحتساب يجب أن يكون أكبر من صفر، والحد الأقصى لأشهر الخدمة بين 1 و20.")
        if start and end and end < start:
            raise serializers.ValidationError({"effective_to": "تاريخ نهاية القاعدة يسبق تاريخ بدايتها."})
        if company and start:
            overlapping = EndOfServiceRuleSet.objects.filter(
                company=company, is_active=True, effective_from__lte=(end or date.max),
            ).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=start))
            if self.instance:
                overlapping = overlapping.exclude(pk=self.instance.pk)
            if overlapping.exists():
                raise serializers.ValidationError({"effective_from": "توجد قاعدة نهاية خدمة نشطة تتداخل مع الفترة المحددة."})
        return attrs


class EndOfServiceSettlementSerializer(serializers.ModelSerializer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance is not None:
            for field in ("employee", "rule_set", "service_end_date"):
                self.fields[field].read_only = True

    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    rule_name = serializers.CharField(source="rule_set.name", read_only=True)
    currency_code = serializers.CharField(source="currency.code", read_only=True)

    class Meta:
        model = EndOfServiceSettlement
        fields = "__all__"
        read_only_fields = (
            "service_start_date", "service_months", "eligible_months",
            "basic_salary_snapshot", "monthly_multiplier_snapshot",
            "max_service_months_snapshot", "base_entitlement", "leave_balance_days_snapshot",
            "leave_daily_divisor_snapshot", "leave_cash_snapshot", "outstanding_loans_snapshot",
            "net_amount", "currency", "status", "created_by", "submitted_at", "approved_by",
            "approved_at", "paid_by", "paid_at", "treasury_transaction", "settlement_expense_account",
            "settlement_payable_account", "settlement_journal_entry",
            "custody_cleared", "custody_clearance_notes", "custody_cleared_by", "custody_cleared_at",
            "created_at", "updated_at",
        )

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        rule_set = attrs.get("rule_set", getattr(self.instance, "rule_set", None))
        end_date = attrs.get("service_end_date", getattr(self.instance, "service_end_date", None))
        reason = attrs.get("reason", getattr(self.instance, "reason", ""))
        if employee and rule_set and rule_set.company_id != employee.company_id:
            raise serializers.ValidationError({"rule_set": "قاعدة نهاية الخدمة يجب أن تتبع شركة الموظف."})
        if employee and employee.status not in (Employee.Status.RESIGNED, Employee.Status.RETIRED):
            raise serializers.ValidationError({"employee": "يجب تسجيل استقالة الموظف أو إحالته للمعاش قبل إنشاء التسوية."})
        expected_exit_date = (
            employee.pension_date if employee and employee.status == Employee.Status.RETIRED
            else employee.termination_date if employee else None
        )
        if employee and end_date and expected_exit_date != end_date:
            raise serializers.ValidationError({"service_end_date": "تاريخ التسوية يجب أن يطابق تاريخ انتهاء الخدمة أو الإحالة للمعاش."})
        if employee and end_date and self.instance is None and EndOfServiceSettlement.objects.filter(
            employee=employee, service_end_date=end_date,
        ).exclude(status=EndOfServiceSettlement.Status.REJECTED).exists():
            raise serializers.ValidationError({"service_end_date": "توجد تسوية غير مرفوضة بالفعل لهذا الموظف وتاريخ انتهاء الخدمة."})
        if rule_set and end_date and (
            not rule_set.is_active or rule_set.effective_from > end_date
            or (rule_set.effective_to and rule_set.effective_to < end_date)
        ):
            raise serializers.ValidationError({"rule_set": "قاعدة نهاية الخدمة غير سارية في تاريخ انتهاء الخدمة."})
        if not (reason or "").strip():
            raise serializers.ValidationError({"reason": "سبب انتهاء الخدمة مطلوب."})
        for field in ("additional_entitlements", "deductions"):
            value = attrs.get(field, getattr(self.instance, field, Decimal("0")))
            if value < 0:
                raise serializers.ValidationError({field: "القيمة لا يمكن أن تكون سالبة."})
        return attrs


class EmployeeInsuranceEventSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)

    class Meta:
        model = EmployeeInsuranceEvent
        fields = "__all__"
        read_only_fields = ("created_by", "created_at")

    def validate(self, attrs):
        employee = attrs.get("employee", getattr(self.instance, "employee", None))
        action = attrs.get("action", getattr(self.instance, "action", None))
        wage = attrs.get("insurance_wage_snapshot", getattr(self.instance, "insurance_wage_snapshot", Decimal("0")))
        effective_date = attrs.get("effective_date", getattr(self.instance, "effective_date", None))
        if employee and effective_date and effective_date < employee.hire_date:
            raise serializers.ValidationError({"effective_date": "تاريخ الحركة التأمينية يسبق تاريخ تعيين الموظف."})
        if action in (EmployeeInsuranceEvent.Action.ENROLLED, EmployeeInsuranceEvent.Action.WAGE_CHANGED, EmployeeInsuranceEvent.Action.REACTIVATED) and wage <= 0:
            raise serializers.ValidationError({"insurance_wage_snapshot": "يجب إدخال أجر تأميني أكبر من صفر لهذه الحركة."})
        if wage < 0:
            raise serializers.ValidationError({"insurance_wage_snapshot": "الأجر التأميني لا يمكن أن يكون سالبًا."})
        return attrs


class EmployeeBenefitSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name_ar", read_only=True)
    currency_code = serializers.CharField(source="employee.currency.code", read_only=True)

    class Meta:
        model = EmployeeBenefit
        fields = "__all__"
        read_only_fields = ("created_by", "created_at", "updated_at")

    def validate(self, attrs):
        start = attrs.get("effective_from", getattr(self.instance, "effective_from", None))
        end = attrs.get("effective_to", getattr(self.instance, "effective_to", None))
        company_cost = attrs.get("monthly_company_cost", getattr(self.instance, "monthly_company_cost", Decimal("0")))
        employee_share = attrs.get("monthly_employee_share", getattr(self.instance, "monthly_employee_share", Decimal("0")))
        if start and end and end < start:
            raise serializers.ValidationError({"effective_to": "تاريخ انتهاء الميزة يسبق تاريخ بدايتها."})
        if company_cost < 0 or employee_share < 0:
            raise serializers.ValidationError("تكلفة الميزة وحصة الموظف لا يمكن أن تكونا سالبتين.")
        return attrs


class SalaryIncreaseDecisionSerializer(serializers.ModelSerializer):
    created_by_name = EmployeeActorNameField(source="created_by", read_only=True, allow_null=True)
    approved_by_name = EmployeeActorNameField(source="approved_by", read_only=True, allow_null=True)
    applied_by_name = EmployeeActorNameField(source="applied_by", read_only=True, allow_null=True)
    employee_count = serializers.SerializerMethodField()

    class Meta:
        model = SalaryIncreaseDecision
        fields = "__all__"
        read_only_fields = ("status", "created_by", "created_by_name", "approved_by", "approved_by_name",
                            "applied_by", "applied_by_name", "approved_at", "applied_at", "created_at", "updated_at")

    def get_employee_count(self, obj):
        return obj.lines.count() if obj.status == SalaryIncreaseDecision.Status.APPLIED else None

    def validate(self, attrs):
        company = attrs.get("company", getattr(self.instance, "company", None))
        department = attrs.get("department", getattr(self.instance, "department", None))
        scope = attrs.get("scope", getattr(self.instance, "scope", SalaryIncreaseDecision.Scope.ALL))
        employee_ids = attrs.get("employee_ids", getattr(self.instance, "employee_ids", []))
        excluded_ids = attrs.get("excluded_employee_ids", getattr(self.instance, "excluded_employee_ids", []))
        effective = attrs.get("effective_month", getattr(self.instance, "effective_month", None))
        value = attrs.get("value", getattr(self.instance, "value", None))
        if effective and effective.day != 1:
            raise serializers.ValidationError({"effective_month": "اختر أول يوم من الشهر المطلوب."})
        if effective and effective < __import__("datetime").date.today().replace(day=1):
            raise serializers.ValidationError({"effective_month": "لا يمكن إنشاء زيادة بأثر رجعي."})
        if value is not None and value <= 0:
            raise serializers.ValidationError({"value": "قيمة الزيادة يجب أن تكون أكبر من صفر."})
        if scope == SalaryIncreaseDecision.Scope.DEPARTMENT and (not department or department.company_id != company.pk):
            raise serializers.ValidationError({"department": "حدد قسمًا تابعًا للشركة."})
        if scope == SalaryIncreaseDecision.Scope.SELECTED:
            if not isinstance(employee_ids, list) or not employee_ids:
                raise serializers.ValidationError({"employee_ids": "حدد موظفًا واحدًا على الأقل."})
            if Employee.objects.filter(company=company, pk__in=employee_ids).count() != len(set(employee_ids)):
                raise serializers.ValidationError({"employee_ids": "قائمة الموظفين تحتوي موظفًا غير تابع للشركة أو معرفًا مكررًا."})
        if not isinstance(excluded_ids, list):
            raise serializers.ValidationError({"excluded_employee_ids": "قائمة الاستثناءات غير صحيحة."})
        if company and excluded_ids and Employee.objects.filter(company=company, pk__in=excluded_ids).count() != len(set(excluded_ids)):
            raise serializers.ValidationError({"excluded_employee_ids": "يوجد موظف مستثنى لا يتبع الشركة."})
        return attrs
