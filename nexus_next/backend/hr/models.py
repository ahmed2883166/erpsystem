"""نماذج الموارد البشرية والحضور والإجازات والسلف والمرتبات ومخرجات احتسابها."""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from companies.models import Branch, Company

from .fields import EncryptedCharField
from .security import sensitive_value_hash


class CompanyScopedModel(models.Model):
    """يوفر أساسًا مشتركًا للنماذج المرتبطة بالشركة."""
    company = models.ForeignKey(Company, on_delete=models.PROTECT)

    class Meta:
        abstract = True


class Department(CompanyScopedModel):
    """يمثل إدارة أو قسمًا تنظيميًا داخل الشركة."""
    code = models.CharField(max_length=30)
    name_ar = models.CharField(max_length=160)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("code",)
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="uq_hr_department_code")]

    def clean(self):
        super().clean()
        if self.branch_id and self.branch.company_id != self.company_id:
            raise ValidationError({"branch": "الفرع يجب أن يتبع نفس الشركة."})
        if self.parent_id and self.parent.company_id != self.company_id:
            raise ValidationError({"parent": "الإدارة الأعلى يجب أن تتبع نفس الشركة."})
        ancestor = self.parent
        visited = set()
        while ancestor:
            if ancestor.pk in visited:
                raise ValidationError({"parent": "يوجد تسلسل إداري دائري بالفعل."})
            visited.add(ancestor.pk)
            if self.pk and ancestor.pk == self.pk:
                raise ValidationError({"parent": "لا يمكن تكوين دورة في التسلسل الإداري."})
            ancestor = ancestor.parent


class JobGrade(CompanyScopedModel):
    """يمثل درجة وظيفية موحدة يمكن ربطها بعدة مسميات داخل الشركة."""
    code = models.CharField(max_length=30)
    name_ar = models.CharField(max_length=120)
    min_salary = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    max_salary = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("code",)
        constraints = [
            models.UniqueConstraint(fields=("company", "code"), name="uq_hr_job_grade_code"),
            models.CheckConstraint(
                condition=Q(min_salary__isnull=True) | Q(max_salary__isnull=True) | Q(max_salary__gte=models.F("min_salary")),
                name="ck_hr_job_grade_salary_range",
            ),
        ]

    def clean(self):
        super().clean()
        if self.min_salary is not None and self.min_salary < 0:
            raise ValidationError({"min_salary": "الحد الأدنى للراتب لا يمكن أن يكون سالبًا."})
        if self.max_salary is not None and self.max_salary < 0:
            raise ValidationError({"max_salary": "الحد الأقصى للراتب لا يمكن أن يكون سالبًا."})
        if self.min_salary is not None and self.max_salary is not None and self.max_salary < self.min_salary:
            raise ValidationError({"max_salary": "الحد الأقصى أقل من الحد الأدنى."})


class JobPosition(CompanyScopedModel):
    """يمثل المسمى الوظيفي ووصفه وطاقته المعتمدة داخل الشركة."""
    code = models.CharField(max_length=30)
    name_ar = models.CharField(max_length=160)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    grade = models.ForeignKey(JobGrade, null=True, blank=True, on_delete=models.PROTECT, related_name="positions")
    job_level = models.CharField(max_length=80, blank=True, verbose_name="المستوى الوظيفي")
    description = models.TextField(blank=True, verbose_name="الوصف الوظيفي")
    approved_headcount = models.PositiveIntegerField(default=0, verbose_name="العدد المعتمد")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("code",)
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="uq_hr_position_code")]

    def clean(self):
        super().clean()
        if self.department_id and self.department.company_id != self.company_id:
            raise ValidationError({"department": "الإدارة يجب أن تتبع نفس الشركة."})
        if self.grade_id and self.grade.company_id != self.company_id:
            raise ValidationError({"grade": "الدرجة الوظيفية يجب أن تتبع نفس الشركة."})


class RecruitmentRequest(CompanyScopedModel):
    """طلب احتياج وظيفي معتمد قبل بدء استقبال المرشحين."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        PENDING = "pending", "بانتظار الاعتماد"
        APPROVED = "approved", "معتمد"
        REJECTED = "rejected", "مرفوض"
        CLOSED = "closed", "مغلق"

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="hr_recruitment_requests")
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    position = models.ForeignKey(JobPosition, on_delete=models.PROTECT, related_name="recruitment_requests")
    headcount = models.PositiveIntegerField(default=1)
    justification = models.TextField()
    target_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_recruitment_requests_created")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_recruitment_requests_approved")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=("company", "status", "branch"), name="hr_recruit_scope_idx")]

    def clean(self):
        super().clean()
        if self.branch_id and self.branch.company_id != self.company_id:
            raise ValidationError({"branch": "الفرع يجب أن يتبع نفس الشركة."})
        if self.position_id and self.position.company_id != self.company_id:
            raise ValidationError({"position": "المسمى الوظيفي يجب أن يتبع نفس الشركة."})
        if self.department_id and self.department.company_id != self.company_id:
            raise ValidationError({"department": "الإدارة يجب أن تتبع نفس الشركة."})
        if self.position_id and self.department_id and self.position.department_id not in (None, self.department_id):
            raise ValidationError({"department": "الإدارة لا تطابق الإدارة المحددة للمسمى الوظيفي."})
        if self.headcount < 1:
            raise ValidationError({"headcount": "عدد الوظائف المطلوبة يجب أن يكون واحدًا على الأقل."})
        if self.status == self.Status.APPROVED and not self.approved_by_id:
            raise ValidationError({"approved_by": "يجب تسجيل معتمد الطلب."})


class RecruitmentCandidate(models.Model):
    """مرشح مرتبط بطلب توظيف ومتابعة مرحلته حتى العرض الوظيفي."""
    class Stage(models.TextChoices):
        APPLIED = "applied", "تقديم"
        SCREENING = "screening", "فرز أولي"
        INTERVIEW = "interview", "مقابلة"
        OFFER = "offer", "عرض وظيفي"
        HIRED = "hired", "تم التعيين"
        REJECTED = "rejected", "مرفوض"
        WITHDRAWN = "withdrawn", "انسحب"

    request = models.ForeignKey(RecruitmentRequest, on_delete=models.PROTECT, related_name="candidates")
    employee = models.OneToOneField("hr.Employee", null=True, blank=True, on_delete=models.PROTECT, related_name="recruitment_source")
    full_name = models.CharField(max_length=180)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    source = models.CharField(max_length=80, blank=True)
    cv_reference = models.CharField(max_length=500, blank=True)
    stage = models.CharField(max_length=12, choices=Stage.choices, default=Stage.APPLIED)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=("request", "stage"), name="hr_candidate_stage_idx")]


class RecruitmentInterview(models.Model):
    """موعد ونتيجة مقابلة مرشح."""
    class Result(models.TextChoices):
        SCHEDULED = "scheduled", "مجدولة"
        PASSED = "passed", "اجتاز"
        FAILED = "failed", "لم يجتز"
        ON_HOLD = "on_hold", "معلق"

    candidate = models.ForeignKey(RecruitmentCandidate, on_delete=models.PROTECT, related_name="interviews")
    scheduled_at = models.DateTimeField()
    interviewer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    result = models.CharField(max_length=12, choices=Result.choices, default=Result.SCHEDULED)
    score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name="درجة المقابلة من 100")
    feedback = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-scheduled_at",)
        constraints = [models.CheckConstraint(condition=Q(score__isnull=True) | (Q(score__gte=0) & Q(score__lte=100)), name="ck_hr_interview_score_range")]

    def clean(self):
        super().clean()
        if self.score is not None and not (0 <= self.score <= 100):
            raise ValidationError({"score": "درجة المقابلة يجب أن تكون بين صفر و100."})


class RecruitmentOffer(models.Model):
    """عرض وظيفي مالي وتعاقدي محفوظ قبل تحويل المرشح إلى موظف."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        SENT = "sent", "مرسل"
        ACCEPTED = "accepted", "مقبول"
        DECLINED = "declined", "مرفوض"
        EXPIRED = "expired", "منتهي"

    candidate = models.OneToOneField(RecruitmentCandidate, on_delete=models.PROTECT, related_name="offer")
    salary = models.DecimalField(max_digits=18, decimal_places=4)
    currency = models.ForeignKey("companies.Currency", on_delete=models.PROTECT)
    contract_type = models.CharField(max_length=16, choices=(("permanent", "دائم"), ("fixed", "محدد المدة"), ("temporary", "مؤقت"), ("part_time", "دوام جزئي")))
    proposed_start_date = models.DateField()
    contract_end_date = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    accepted_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if self.salary < 0:
            raise ValidationError({"salary": "الراتب المعروض لا يمكن أن يكون سالبًا."})
        if self.contract_end_date and self.contract_end_date < self.proposed_start_date:
            raise ValidationError({"contract_end_date": "نهاية العقد تسبق تاريخ بدء العمل."})
        if self.candidate_id and self.currency_id and self.currency_id != self.candidate.request.company.base_currency_id:
            raise ValidationError({"currency": "عملة العرض يجب أن تطابق العملة الأساسية للشركة."})


class Employee(CompanyScopedModel):
    """يحفظ الملف الوظيفي والبيانات الأساسية للموظف."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_employee_profiles")

    class Status(models.TextChoices):
        ACTIVE = "active", "نشط"
        LEAVE = "leave", "إجازة"
        UNPAID_LEAVE = "unpaid_leave", "إجازة بدون راتب"
        SUSPENDED = "suspended", "موقوف"
        RESIGNED = "resigned", "مستقيل"
        RETIRED = "retired", "متقاعد"

    class EmploymentStatus(models.TextChoices):
        PERMANENT = "permanent", "مثبت"
        COMPREHENSIVE_REWARD = "comprehensive_reward", "مكافأة شاملة"
        UNPAID_LEAVE = "unpaid_leave", "إجازة بدون عمل"
        RESIGNED = "resigned", "استقالة"
        RETIRED = "retired", "معاش"

    class ContractType(models.TextChoices):
        PERMANENT = "permanent", "دائم"
        FIXED = "fixed", "محدد المدة"
        TEMPORARY = "temporary", "مؤقت"
        PART_TIME = "part_time", "دوام جزئي"

    code = models.CharField(max_length=30)
    full_name_ar = models.CharField(max_length=180)
    full_name_en = models.CharField(max_length=180, blank=True)
    birth_date = models.DateField(null=True, blank=True, verbose_name="تاريخ الميلاد")
    national_id = EncryptedCharField(max_length=512, blank=True)
    national_id_hash = models.CharField(max_length=64, blank=True, default="", editable=False, db_index=True)
    insurance_number = EncryptedCharField(max_length=512, blank=True)
    insurance_number_hash = models.CharField(max_length=64, blank=True, default="", editable=False, db_index=True)
    is_insured = models.BooleanField(default=False, verbose_name="خاضع للتأمينات")
    insurance_wage = models.DecimalField(max_digits=18, decimal_places=4, default=0, verbose_name="الأجر التأميني")
    employment_status = models.CharField(max_length=24, choices=EmploymentStatus.choices, default=EmploymentStatus.PERMANENT)
    pension_date = models.DateField(null=True, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    address = models.TextField(blank=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="employees")
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    position = models.ForeignKey(JobPosition, null=True, blank=True, on_delete=models.PROTECT)
    manager = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="direct_reports")
    contract_type = models.CharField(max_length=16, choices=ContractType.choices, default=ContractType.PERMANENT)
    hire_date = models.DateField()
    contract_end_date = models.DateField(null=True, blank=True)
    termination_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    basic_salary = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    currency = models.ForeignKey("companies.Currency", on_delete=models.PROTECT)
    payment_method = models.CharField(max_length=12, choices=(("bank", "تحويل بنكي"), ("cash", "نقدي")), default="bank")
    bank_name = models.CharField(max_length=120, blank=True)
    bank_account = EncryptedCharField(max_length=512, blank=True)
    bank_account_hash = models.CharField(max_length=64, blank=True, default="", editable=False, db_index=True)
    cost_center = models.ForeignKey("accounting.CostCenter", null=True, blank=True, on_delete=models.PROTECT)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_employees_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("code",)
        permissions = [("view_sensitive_employee_data", "Can view full sensitive employee identifiers")]
        constraints = [
            models.UniqueConstraint(fields=("company", "code"), name="uq_hr_employee_code"),
            models.UniqueConstraint(fields=("company", "user"), condition=Q(user__isnull=False), name="uq_hr_employee_company_user"),
        ]
        indexes = [
            models.Index(fields=("company", "status", "branch"), name="hr_employee_scope_idx"),
            models.Index(fields=("company", "department", "status"), name="hr_employee_dept_idx"),
        ]

    def save(self, *args, **kwargs):
        self.national_id_hash = sensitive_value_hash(self.national_id)
        self.insurance_number_hash = sensitive_value_hash(self.insurance_number)
        self.bank_account_hash = sensitive_value_hash(self.bank_account)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            update_fields = set(update_fields)
            if "national_id" in update_fields:
                update_fields.add("national_id_hash")
            if "insurance_number" in update_fields:
                update_fields.add("insurance_number_hash")
            if "bank_account" in update_fields:
                update_fields.add("bank_account_hash")
            kwargs["update_fields"] = update_fields
        if not self.currency_id and self.company_id:
            self.currency_id = self.company.base_currency_id
        if self.pk:
            previous_salary = type(self).objects.filter(pk=self.pk).values_list("basic_salary", flat=True).first()
            if (previous_salary is not None and previous_salary != self.basic_salary
                    and not getattr(self, "_salary_history_update", False)):
                raise ValidationError({"basic_salary": "لا تعدّل الراتب الأساسي مباشرة؛ سجّل التغيير من شاشة تاريخ الرواتب لضمان حفظ الأثر التاريخي."})
        return super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.branch_id and self.branch.company_id != self.company_id:
            raise ValidationError({"branch": "الفرع يجب أن يتبع نفس الشركة."})
        for field in ("department", "position", "manager", "cost_center"):
            value = getattr(self, field, None)
            if value and value.company_id != self.company_id:
                raise ValidationError({field: "يجب أن يتبع نفس الشركة."})
        if self.currency_id and self.company_id and self.currency_id != self.company.base_currency_id:
            raise ValidationError({"currency": "عملة راتب الموظف يجب أن تطابق العملة الأساسية للشركة."})
        if self.basic_salary < 0:
            raise ValidationError({"basic_salary": "الراتب الأساسي لا يمكن أن يكون سالبًا."})
        if self.insurance_wage < 0:
            raise ValidationError({"insurance_wage": "الأجر التأميني لا يمكن أن يكون سالبًا."})
        if self.employment_status == self.EmploymentStatus.RETIRED and not self.pension_date:
            raise ValidationError({"pension_date": "أدخل تاريخ الإحالة للمعاش عند اختيار موقف معاش."})
        if self.termination_date and self.termination_date < self.hire_date:
            raise ValidationError({"termination_date": "تاريخ انتهاء الخدمة يسبق تاريخ التعيين."})


class PayrollComponent(CompanyScopedModel):
    """يعرّف عنصر استحقاق أو استقطاع قابلًا للاستخدام في المرتبات."""
    class Kind(models.TextChoices):
        EARNING = "earning", "استحقاق"
        DEDUCTION = "deduction", "استقطاع موظف"
        EMPLOYER_SHARE = "employer_share", "حصة صاحب العمل"

    class Method(models.TextChoices):
        FIXED = "fixed", "مبلغ ثابت"
        PERCENT_BASIC = "percent_basic", "نسبة من الأساسي"
        PER_DAY = "per_day", "حسب الأيام"
        PER_HOUR = "per_hour", "حسب الساعات"
        FRIDAY_DOUBLE_DAY = "friday_double_day", "عمل الجمعة بضعف اليومية"
        EMPLOYEE_INSURANCE = "employee_insurance", "تأمينات الموظف حسب القواعد"
        EMPLOYER_INSURANCE = "employer_insurance", "تأمينات صاحب العمل حسب القواعد"
        PROGRESSIVE_TAX = "progressive_tax", "ضريبة شرائح حسب القواعد"
        MANUAL = "manual", "إدخال يدوي"

    code = models.CharField(max_length=32)
    name_ar = models.CharField(max_length=160)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.FIXED)
    default_value = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    affects_taxable_base = models.BooleanField(default=False)
    affects_insurance_base = models.BooleanField(default=False)
    pay_during_unpaid_leave = models.BooleanField(
        default=False,
        verbose_name="يصرف أثناء الإجازة بدون راتب",
        help_text="يُستخدم للاستحقاقات التي تستمر وفق سياسة الشركة أثناء الإجازة بدون راتب.",
    )
    requires_approval = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_bonus = models.BooleanField(default=False, verbose_name="مكون مكافأة")
    expense_account = models.ForeignKey("accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT, related_name="payroll_components_expense")
    payable_account = models.ForeignKey("accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT, related_name="payroll_components_payable")

    class Meta:
        ordering = ("kind", "code")
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="uq_hr_component_code")]

    def clean(self):
        super().clean()
        for field in ("expense_account", "payable_account"):
            account = getattr(self, field, None)
            if account and account.company_id != self.company_id:
                raise ValidationError({field: "الحساب المحاسبي يجب أن يتبع نفس الشركة."})
        if self.is_bonus and (
            self.kind != self.Kind.EARNING
            or self.method not in (self.Method.FIXED, self.Method.PERCENT_BASIC, self.Method.PER_DAY)
        ):
            raise ValidationError({"is_bonus": "المكافأة يجب أن تكون استحقاقًا بطريقة مبلغ ثابت أو نسبة من الأساسي أو عدد أيام."})
        if self.is_bonus and self.default_value <= 0:
            raise ValidationError({"default_value": "قيمة تعريف المكافأة يجب أن تكون أكبر من صفر."})
        if (
            self.company_id
            and self.company.country == Company.Country.SAUDI_ARABIA
            and self.method == self.Method.PROGRESSIVE_TAX
        ):
            raise ValidationError({"method": "لا توجد ضريبة دخل على رواتب الموظفين في السعودية؛ استخدم إعدادات التأمينات GOSI فقط."})


class EmployeeComponent(models.Model):
    """يربط عنصر المرتبات بموظف وقيمته أو طريقة احتسابه."""
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="compensation_items")
    component = models.ForeignKey(PayrollComponent, on_delete=models.PROTECT, related_name="employee_assignments")
    value = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-effective_from",)
        constraints = [models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")), name="ck_hr_component_dates")]

    def clean(self):
        super().clean()
        if self.employee_id and self.component_id and self.employee.company_id != self.component.company_id:
            raise ValidationError("عنصر المرتب والموظف يجب أن يتبعا نفس الشركة.")
        if self.component_id and self.component.is_bonus:
            raise ValidationError("المكافآت تُدار من شاشة احتساب المكافآت ولا تُسجل كعنصر دوري للموظف.")
        if self.value is not None and self.value < 0:
            raise ValidationError({"value": "قيمة العنصر لا يمكن أن تكون سالبة."})


class AttendanceRecord(models.Model):
    """يسجل حالة حضور الموظف في يوم محدد."""
    class Status(models.TextChoices):
        PRESENT = "present", "حضور"
        ABSENT = "absent", "غياب"
        LEAVE = "leave", "إجازة"
        UNPAID_LEAVE = "unpaid_leave", "إجازة بدون راتب"
        HOLIDAY = "holiday", "عطلة"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="attendance")
    work_date = models.DateField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PRESENT)
    worked_hours = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    overtime_hours = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    friday_worked = models.BooleanField(default=False)
    late_minutes = models.PositiveIntegerField(default=0)
    notes = models.CharField(max_length=300, blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        ordering = ("work_date", "employee__code")
        constraints = [models.UniqueConstraint(fields=("employee", "work_date"), name="uq_hr_attendance_day")]
        indexes = [models.Index(fields=("employee", "work_date"), name="hr_attendance_period_idx")]

    @staticmethod
    def _is_locked_by_paid_payroll(employee_id, work_date):
        employee = Employee.objects.only("company_id").get(pk=employee_id)
        return PayrollCycle.objects.filter(
            company_id=employee.company_id, results__employee_id=employee_id,
            period_start__lte=work_date, period_end__gte=work_date,
            status__in=(PayrollCycle.Status.POSTED, PayrollCycle.Status.PAYMENT_PENDING, PayrollCycle.Status.PAID),
        ).exists()

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).values("employee_id", "work_date").first()
            if old and (self._is_locked_by_paid_payroll(old["employee_id"], old["work_date"])
                        or self._is_locked_by_paid_payroll(self.employee_id, self.work_date)):
                raise ValidationError("لا يمكن تعديل الحضور بعد ترحيل أو صرف مرتبات الفترة؛ استخدم إجراء تصحيح موثق.")
        elif self._is_locked_by_paid_payroll(self.employee_id, self.work_date):
            raise ValidationError("لا يمكن إضافة حضور لفترة مرتبات مرحلة أو مصروفة.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self._is_locked_by_paid_payroll(self.employee_id, self.work_date):
            raise ValidationError("لا يمكن حذف الحضور بعد ترحيل أو صرف مرتبات الفترة؛ استخدم إجراء تصحيح موثق.")
        return super().delete(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.worked_hours < 0 or self.overtime_hours < 0:
            raise ValidationError("ساعات العمل لا يمكن أن تكون سالبة.")


class LeaveRequest(models.Model):
    """يمثل طلب إجازة الموظف وفترة الإجازة وحالتها."""
    class Kind(models.TextChoices):
        ANNUAL = "annual", "سنوية"
        SICK = "sick", "مرضية"
        EMERGENCY = "emergency", "عارضة"
        UNPAID = "unpaid", "بدون راتب"

    class Status(models.TextChoices):
        PENDING = "pending", "قيد المراجعة"
        APPROVED = "approved", "معتمدة"
        REJECTED = "rejected", "مرفوضة"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="leave_requests")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.DecimalField(max_digits=8, decimal_places=2)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="created_hr_leave_requests")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="approved_hr_leaves")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-start_date",)
        constraints = [models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")) & Q(days__gt=0), name="ck_hr_leave_dates_days")]

    def clean(self):
        super().clean()
        if self.end_date < self.start_date or self.days <= 0:
            raise ValidationError("راجع فترة الإجازة وعدد الأيام.")



class EmployeeLeaveBalance(models.Model):
    """رصيد سنوي موثق؛ الاستخدام يحسب من طلبات الإجازة المعتمدة ولا يُدخل يدويًا."""

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="leave_balances")
    kind = models.CharField(max_length=16, choices=LeaveRequest.Kind.choices, default=LeaveRequest.Kind.ANNUAL)
    year = models.PositiveSmallIntegerField()
    opening_days = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    accrued_days = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    carryover_days = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    adjustment_days = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-year", "employee__code", "kind")
        constraints = [
            models.UniqueConstraint(fields=("employee", "kind", "year"), name="uq_hr_leave_balance_year"),
            models.CheckConstraint(
                condition=Q(opening_days__gte=0) & Q(accrued_days__gte=0) & Q(carryover_days__gte=0),
                name="ck_hr_leave_balance_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=("employee", "year", "kind"), name="hr_leave_balance_idx")]

    def clean(self):
        super().clean()
        if self.year < 2000 or self.year > 2200:
            raise ValidationError({"year": "سنة رصيد الإجازة غير صحيحة."})
        if min(self.opening_days, self.accrued_days, self.carryover_days) < 0:
            raise ValidationError("أرصدة الإجازات الأساسية لا يمكن أن تكون سالبة.")

    @property
    def used_days(self):
        from datetime import date
        total = LeaveRequest.objects.filter(
            employee_id=self.employee_id, kind=self.kind,
            status=LeaveRequest.Status.APPROVED,
            start_date__gte=date(self.year, 1, 1),
            start_date__lte=date(self.year, 12, 31),
        ).aggregate(total=models.Sum("days"))["total"]
        return total or 0

    @property
    def available_days(self):
        return self.opening_days + self.accrued_days + self.carryover_days + self.adjustment_days - self.used_days

class EmployeeBusinessTrip(models.Model):
    """طلب مأمورية عمل وتسويتها المالية مع اعتماد مستقل وسجل تدقيقي."""

    class Status(models.TextChoices):
        PENDING = "pending", "بانتظار الاعتماد"
        APPROVED = "approved", "معتمدة"
        REJECTED = "rejected", "مرفوضة"
        SETTLED = "settled", "تمت التسوية"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="business_trips")
    destination = models.CharField(max_length=180)
    purpose = models.TextField()
    start_date = models.DateField()
    end_date = models.DateField()
    currency = models.ForeignKey("companies.Currency", on_delete=models.PROTECT)
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=1)
    exchange_rate_date = models.DateField(null=True, blank=True)
    per_diem_rate = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    per_diem_days = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    expected_expenses = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    advance_amount = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    advance_receivable_account = models.ForeignKey(
        "accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT,
        related_name="employee_business_trip_advances",
    )
    advance_transaction = models.OneToOneField(
        "treasury.TreasuryTransaction", null=True, blank=True, on_delete=models.PROTECT,
        related_name="employee_business_trip_advance",
    )
    actual_expenses = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    settlement_note = models.TextField(blank=True)
    settlement_date = models.DateField(null=True, blank=True)
    settlement_expense_account = models.ForeignKey(
        "accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT,
        related_name="employee_business_trip_expenses",
    )
    settlement_payable_account = models.ForeignKey(
        "accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT,
        related_name="employee_business_trip_payables",
    )
    settlement_journal_entry = models.OneToOneField(
        "accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT,
        related_name="employee_business_trip_settlement",
    )
    settlement_cash_transaction = models.OneToOneField(
        "treasury.TreasuryTransaction", null=True, blank=True, on_delete=models.PROTECT,
        related_name="employee_business_trip_settlement_cash",
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="created_hr_business_trips")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="decided_hr_business_trips")
    decided_at = models.DateTimeField(null=True, blank=True)
    settled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="settled_hr_business_trips")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-start_date", "-id")
        indexes = [models.Index(fields=("employee", "status", "start_date"), name="hr_trip_emp_status_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="ck_hr_trip_dates"),
            models.CheckConstraint(condition=Q(exchange_rate__gt=0), name="ck_hr_trip_fx_positive"),
            models.CheckConstraint(condition=Q(per_diem_rate__gte=0) & Q(per_diem_days__gte=0) & Q(expected_expenses__gte=0) & Q(advance_amount__gte=0), name="ck_hr_trip_amounts_nonnegative"),
            models.CheckConstraint(condition=Q(actual_expenses__isnull=True) | Q(actual_expenses__gte=0), name="ck_hr_trip_actual_nonnegative"),
        ]

    @property
    def per_diem_total(self):
        return self.per_diem_rate * self.per_diem_days

    @property
    def expected_total(self):
        return self.per_diem_total + self.expected_expenses

    @property
    def settlement_difference(self):
        if self.actual_expenses is None:
            return None
        return self.advance_amount - self.actual_expenses

    @property
    def expected_total_base(self):
        return self.expected_total * self.exchange_rate

    @property
    def advance_amount_base(self):
        return self.advance_amount * self.exchange_rate

    @property
    def actual_expenses_base(self):
        if self.actual_expenses is None:
            return None
        return self.actual_expenses * self.exchange_rate

    @property
    def settlement_difference_base(self):
        difference = self.settlement_difference
        return None if difference is None else difference * self.exchange_rate

    def clean(self):
        super().clean()
        if self.end_date < self.start_date:
            raise ValidationError({"end_date": "تاريخ نهاية المأمورية يسبق تاريخ بدايتها."})
        if self.exchange_rate <= 0:
            raise ValidationError({"exchange_rate": "سعر الصرف يجب أن يكون أكبر من صفر."})
        if self.employee_id and self.currency_id:
            if self.currency_id == self.employee.company.base_currency_id:
                if self.exchange_rate != Decimal("1"):
                    raise ValidationError({"exchange_rate": "سعر صرف العملة الأساسية يجب أن يساوي 1."})
            else:
                from companies.models import ExchangeRate
                if self.exchange_rate_date and self.start_date and self.exchange_rate_date > self.start_date:
                    raise ValidationError({"exchange_rate_date": "تاريخ سعر الصرف لا يجوز أن يتجاوز تاريخ بداية المأمورية."})
                if not self.exchange_rate_date or not ExchangeRate.objects.filter(
                    company_id=self.employee.company_id, currency_id=self.currency_id,
                    rate_date=self.exchange_rate_date, rate=self.exchange_rate,
                ).exists():
                    raise ValidationError({"exchange_rate": "سعر العملة الأجنبية يجب أن يطابق سعرًا معتمدًا مسجلًا للشركة وتاريخ السعر."})
        for field in ("per_diem_rate", "per_diem_days", "expected_expenses", "advance_amount"):
            if getattr(self, field) < 0:
                raise ValidationError({field: "القيمة لا يمكن أن تكون سالبة."})
        if self.actual_expenses is not None and self.actual_expenses < 0:
            raise ValidationError({"actual_expenses": "المصروف الفعلي لا يمكن أن يكون سالبًا."})


class EmployeeLoan(models.Model):
    """يمثل سلفة أو قرض موظف وجدول استرداده."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        PENDING = "pending", "بانتظار اعتماد الصرف"
        ACTIVE = "active", "سارية"
        SETTLED = "settled", "مسددة"
        SUSPENDED = "suspended", "موقوفة"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="loans")
    reference = models.CharField(max_length=40)
    issue_date = models.DateField()
    principal = models.DecimalField(max_digits=18, decimal_places=4)
    installment_count = models.PositiveSmallIntegerField()
    installment_amount = models.DecimalField(max_digits=18, decimal_places=4)
    receivable_account = models.ForeignKey("accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT)
    disbursement_transaction = models.OneToOneField("treasury.TreasuryTransaction", null=True, blank=True, on_delete=models.PROTECT, related_name="employee_loan")
    disbursed_at = models.DateTimeField(null=True, blank=True)
    disbursed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="disbursed_employee_loans")
    outstanding_balance = models.DecimalField(max_digits=18, decimal_places=4)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    notes = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("employee", "reference"), name="uq_hr_loan_reference")]

    def clean(self):
        super().clean()
        if self.principal <= 0 or self.installment_count <= 0 or self.installment_amount <= 0:
            raise ValidationError("قيمة السلفة وعدد الأقساط وقيمة القسط يجب أن تكون موجبة.")
        if self.outstanding_balance < 0 or self.outstanding_balance > self.principal:
            raise ValidationError("رصيد السلفة المتبقي غير صحيح.")


class EmployeeSalaryHistory(models.Model):
    """يحفظ تاريخ تغييرات راتب الموظف وأسبابها."""
    class ChangeType(models.TextChoices):
        ANNUAL_RAISE = "annual_raise", "زيادة سنوية"
        PROMOTION = "promotion", "ترقية"
        ADJUSTMENT = "adjustment", "تعديل"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="salary_history")
    effective_date = models.DateField()
    previous_salary = models.DecimalField(max_digits=18, decimal_places=4)
    new_salary = models.DecimalField(max_digits=18, decimal_places=4)
    change_type = models.CharField(max_length=16, choices=ChangeType.choices, default=ChangeType.ADJUSTMENT)
    reason = models.TextField(blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-effective_date", "-id")
        constraints = [models.CheckConstraint(condition=Q(new_salary__gte=0) & Q(previous_salary__gte=0), name="ck_hr_salary_nonnegative")]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("سجل تاريخ الراتب غير قابل للتعديل؛ سجّل تصحيحًا جديدًا بتاريخ سريان مناسب.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("لا يمكن حذف سجل تاريخ الراتب للحفاظ على الأثر التاريخي.")


class LoanInstallment(models.Model):
    """يمثل قسطًا مستحقًا من سلفة الموظف وحالة سداده."""
    class Status(models.TextChoices):
        DUE = "due", "مستحق"
        PAID = "paid", "مسدد"
        PARTIAL = "partial", "مسدد جزئيًا"
        WAIVED = "waived", "معفى"

    loan = models.ForeignKey(EmployeeLoan, on_delete=models.PROTECT, related_name="installments")
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=18, decimal_places=4)
    paid_amount = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    paid_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DUE)
    payroll_cycle = models.ForeignKey("hr.PayrollCycle", null=True, blank=True, on_delete=models.PROTECT, related_name="loan_installments")

    class Meta:
        ordering = ("due_date", "id")
        constraints = [models.UniqueConstraint(fields=("loan", "due_date"), name="uq_hr_loan_installment_date"), models.CheckConstraint(condition=Q(amount__gt=0) & Q(paid_amount__gte=0) & Q(paid_amount__lte=models.F("amount")), name="ck_hr_loan_installment_amount")]


class PayrollRuleSet(CompanyScopedModel):
    """يحفظ قواعد احتساب المرتبات والاشتراكات للفترة المعتمدة."""
    country = models.CharField(max_length=2, choices=(("EG", "مصر"), ("SA", "السعودية")))
    name = models.CharField(max_length=120)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    configuration = models.JSONField(default=dict, blank=True)
    retirement_age = models.PositiveSmallIntegerField(
        choices=((60, "60 سنة"), (61, "61 سنة")),
        default=60,
        verbose_name="سن التقاعد المعتمد",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-effective_from",)
        constraints = [
            models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")), name="ck_hr_ruleset_dates"),
            models.CheckConstraint(condition=Q(retirement_age__in=(60, 61)), name="ck_hr_ruleset_retirement_age"),
        ]

    def clean(self):
        super().clean()
        if self.country != self.company.country:
            raise ValidationError({"country": "بلد مجموعة القواعد يجب أن يطابق بلد الشركة."})
        configuration = self.configuration if isinstance(self.configuration, dict) else {}
        if self.country == Company.Country.SAUDI_ARABIA and configuration.get("tax"):
            raise ValidationError({"configuration": "لا تُطبق ضريبة دخل على رواتب الموظفين في السعودية؛ تُحفظ قواعد GOSI فقط."})

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old and old.payrollcycle_set.exists():
                protected = ("company_id", "country", "name", "effective_from", "configuration", "retirement_age")
                if any(getattr(old, field) != getattr(self, field) for field in protected):
                    raise ValidationError("مجموعة القواعد مرتبطة بدورة مرتبات؛ لا يمكن تعديل إعداداتها. أنشئ إصدارًا جديدًا بتاريخ سريان جديد.")
                if old.effective_to != self.effective_to:
                    if self.effective_to is None or (old.effective_to and self.effective_to > old.effective_to):
                        raise ValidationError("يمكن إغلاق فترة القواعد أو تقصيرها فقط؛ لا يمكن إعادة فتحها أو تمديدها.")
                    if old.payrollcycle_set.filter(period_end__gt=self.effective_to).exists():
                        raise ValidationError("توجد دورة مرتبات بعد تاريخ الإغلاق المقترح؛ لا يمكن تغيير قواعدها بأثر رجعي.")
        return super().save(*args, **kwargs)


class PayrollCycle(CompanyScopedModel):
    """يمثل دورة المرتبات والفترة التي يجري احتسابها."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        CALCULATED = "calculated", "تم الاحتساب"
        REVIEW = "review", "تحت المراجعة"
        APPROVED = "approved", "معتمدة"
        POSTED = "posted", "مرحّلة"
        PAYMENT_PENDING = "payment_pending", "بانتظار اعتماد الصرف"
        PAID = "paid", "تم الصرف"

    period_start = models.DateField()
    period_end = models.DateField()
    payment_date = models.DateField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    rule_set = models.ForeignKey(PayrollRuleSet, null=True, blank=True, on_delete=models.PROTECT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="created_payroll_cycles")
    calculated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="calculated_payroll_cycles")
    calculated_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="reviewed_payroll_cycles")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="approved_payroll_cycles")
    approved_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="posted_payroll_cycles")
    posted_at = models.DateTimeField(null=True, blank=True)
    payment_prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="prepared_payroll_payments")
    payment_prepared_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="paid_payroll_cycles")
    paid_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.OneToOneField("accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="payroll_cycle")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-period_start",)
        constraints = [models.UniqueConstraint(fields=("company", "period_start", "period_end"), name="uq_hr_payroll_period"), models.CheckConstraint(condition=Q(period_end__gte=models.F("period_start")), name="ck_hr_payroll_period_dates")]

    def clean(self):
        super().clean()
        if self.period_end < self.period_start or not (self.period_start <= self.payment_date):
            raise ValidationError("راجع بداية ونهاية الفترة وتاريخ الصرف.")
        if self.rule_set_id and self.rule_set.company_id != self.company_id:
            raise ValidationError({"rule_set": "مجموعة القواعد يجب أن تتبع نفس الشركة."})
        if self.journal_entry_id and self.journal_entry.company_id != self.company_id:
            raise ValidationError({"journal_entry": "قيد المرتبات يجب أن يتبع نفس الشركة."})

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old and old.status in (self.Status.APPROVED, self.Status.POSTED, self.Status.PAID):
                protected = ("company_id", "period_start", "period_end", "payment_date", "rule_set_id")
                if any(getattr(old, key) != getattr(self, key) for key in protected):
                    raise ValidationError("الدورة المرحلة أو المصروفة لا يمكن تغيير بياناتها الأساسية.")
        return super().save(*args, **kwargs)


class PayrollPosting(models.Model):
    """يربط دورة المرتبات بقيود اليومية الناتجة عن ترحيلها."""
    cycle = models.ForeignKey(PayrollCycle, on_delete=models.PROTECT, related_name="postings")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="payroll_postings")
    journal_entry = models.OneToOneField("accounting.JournalEntry", on_delete=models.PROTECT, related_name="payroll_posting")
    payment_journal_entry = models.OneToOneField("accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="payroll_payment_posting")
    payment_treasury_transaction = models.OneToOneField("treasury.TreasuryTransaction", null=True, blank=True, on_delete=models.PROTECT, related_name="payroll_posting")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("branch__code",)
        constraints = [models.UniqueConstraint(fields=("cycle", "branch"), name="uq_hr_payroll_posting_branch")]


class PayrollResult(models.Model):
    """يحفظ نتيجة احتساب المرتبات لموظف ضمن دورة محددة."""
    cycle = models.ForeignKey(PayrollCycle, on_delete=models.PROTECT, related_name="results")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payroll_results")
    basic_salary_snapshot = models.DecimalField(max_digits=18, decimal_places=4)
    earnings_total = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    employee_deductions_total = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    employer_share_total = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    employer_share_display_addition = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    employer_share_display_offset = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    net_pay = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    company_cost = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    calculation_snapshot = models.JSONField(default=dict, blank=True)
    manual_adjustment_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("cycle", "employee"), name="uq_hr_payroll_employee_cycle")]
        ordering = ("employee__code",)

    @property
    def displayed_earnings_total(self):
        return self.earnings_total + self.employer_share_display_addition

    @property
    def displayed_deductions_total(self):
        return self.employee_deductions_total + self.employer_share_display_offset

    def clean(self):
        super().clean()
        if self.cycle_id and self.employee_id and self.cycle.company_id != self.employee.company_id:
            raise ValidationError("الموظف ودورة المرتبات يجب أن يتبعا نفس الشركة.")
        if self.employer_share_display_addition != self.employer_share_total or self.employer_share_display_offset != self.employer_share_total:
            raise ValidationError("يجب إظهار حصة صاحب العمل بالقيمة نفسها في جانبي الكشف.")
        if self.net_pay != self.earnings_total - self.employee_deductions_total:
            raise ValidationError("صافي المرتب يجب ألا يتأثر بعرض حصة صاحب العمل.")


class PayrollResultLine(models.Model):
    """يمثل تفصيل استحقاق أو استقطاع ضمن نتيجة المرتبات."""
    result = models.ForeignKey(PayrollResult, on_delete=models.PROTECT, related_name="lines")
    component = models.ForeignKey(PayrollComponent, null=True, blank=True, on_delete=models.PROTECT)
    code_snapshot = models.CharField(max_length=32)
    name_snapshot = models.CharField(max_length=160)
    kind_snapshot = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=18, decimal_places=4)
    display_only = models.BooleanField(default=False)
    calculation_snapshot = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("id",)

class EmployeeBonusRun(CompanyScopedModel):
    """دفعة مكافآت مجمعة تُحتسب مرة واحدة وتُدرج في دورة المرتبات المناسبة."""
    class Scope(models.TextChoices):
        ALL = "all", "كل الموظفين"
        PERMANENT = "permanent", "المثبتون"
        COMPREHENSIVE_REWARD = "comprehensive_reward", "المكافأة الشاملة"
        TEMPORARY = "temporary", "المؤقتون"
        DEPARTMENT = "department", "قسم محدد"
        SELECTED = "selected", "موظفون محددون"

    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        CALCULATED = "calculated", "تم الاحتساب"
        APPROVED = "approved", "معتمدة"
        INCLUDED = "included", "أدرجت في دورة المرتبات"

    number = models.CharField(max_length=50)
    component = models.ForeignKey(PayrollComponent, on_delete=models.PROTECT, related_name="bonus_runs")
    effective_date = models.DateField()
    scope = models.CharField(max_length=24, choices=Scope.choices, default=Scope.ALL)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name="bonus_runs")
    employee_ids = models.JSONField(default=list, blank=True)
    excluded_employee_ids = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    payroll_cycle = models.ForeignKey("hr.PayrollCycle", null=True, blank=True, on_delete=models.PROTECT, related_name="bonus_runs")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="employee_bonus_runs_created")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="employee_bonus_runs_approved")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-effective_date", "-id")
        constraints = [
            models.UniqueConstraint(fields=("company", "number"), name="uq_hr_bonus_run_number"),
        ]

    def clean(self):
        super().clean()
        if self.component_id and (
            self.component.company_id != self.company_id or not self.component.is_bonus
        ):
            raise ValidationError({"component": "اختر تعريف مكافأة نشطًا تابعًا لنفس الشركة."})
        if self.department_id and self.department.company_id != self.company_id:
            raise ValidationError({"department": "القسم يجب أن يتبع نفس الشركة."})
        if self.scope == self.Scope.DEPARTMENT and not self.department_id:
            raise ValidationError({"department": "حدد القسم المستهدف."})
        if self.scope == self.Scope.SELECTED and not self.employee_ids:
            raise ValidationError({"employee_ids": "حدد موظفًا واحدًا على الأقل."})
        if self.payroll_cycle_id and self.payroll_cycle.company_id != self.company_id:
            raise ValidationError({"payroll_cycle": "دورة المرتبات يجب أن تتبع نفس الشركة."})


class EmployeeBonusLine(models.Model):
    """حصة موظف واحدة من دفعة المكافآت مع لقطة أساس الاحتساب."""
    run = models.ForeignKey(EmployeeBonusRun, on_delete=models.PROTECT, related_name="lines")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="bonus_lines")
    basic_salary_snapshot = models.DecimalField(max_digits=18, decimal_places=4)
    amount = models.DecimalField(max_digits=18, decimal_places=4)
    currency_code_snapshot = models.CharField(max_length=8)
    calculation_snapshot = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("employee__code",)
        constraints = [
            models.UniqueConstraint(fields=("run", "employee"), name="uq_hr_bonus_run_employee"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_hr_bonus_line_positive"),
        ]

    def clean(self):
        super().clean()
        if self.run_id and self.employee_id and self.run.company_id != self.employee.company_id:
            raise ValidationError("المكافأة والموظف يجب أن يتبعا نفس الشركة.")




class EmployeeDisciplinaryAction(models.Model):
    """سجل إنذارات وجزاءات وتحقيقات الموظف مع اعتماد مستقل وأثر تدقيقي."""

    class Kind(models.TextChoices):
        VERBAL_WARNING = "verbal_warning", "تنبيه شفهي"
        WRITTEN_WARNING = "written_warning", "إنذار كتابي"
        INVESTIGATION = "investigation", "إحالة للتحقيق"
        DEDUCTION = "deduction", "خصم"
        SUSPENSION = "suspension", "إيقاف عن العمل"

    class Status(models.TextChoices):
        PENDING = "pending", "بانتظار الاعتماد"
        APPROVED = "approved", "معتمد"
        REJECTED = "rejected", "مرفوض"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="disciplinary_actions")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    incident_date = models.DateField()
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    deduction_amount = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    reason = models.TextField()
    employee_response = models.TextField(blank=True)
    reference = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="created_hr_disciplinary_actions")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="decided_hr_disciplinary_actions")
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-incident_date", "-id")
        indexes = [models.Index(fields=("employee", "status", "incident_date"), name="hr_disc_emp_status_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(deduction_amount__gte=0), name="ck_hr_disc_deduction_nonnegative"),
            models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_from__isnull=True) | Q(effective_to__gte=models.F("effective_from")), name="ck_hr_disc_effective_dates"),
        ]

    def clean(self):
        super().clean()
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "تاريخ نهاية الجزاء يسبق تاريخ بدايته."})
        if self.deduction_amount < 0:
            raise ValidationError({"deduction_amount": "قيمة الخصم لا يمكن أن تكون سالبة."})
        if self.kind == self.Kind.DEDUCTION and self.deduction_amount <= 0:
            raise ValidationError({"deduction_amount": "أدخل قيمة الخصم المعتمدة."})
        if self.kind != self.Kind.DEDUCTION and self.deduction_amount:
            raise ValidationError({"deduction_amount": "قيمة الخصم تستخدم مع نوع الجزاء خصم فقط."})


class EmployeeFamilyMember(models.Model):
    """بيانات أفراد أسرة الموظف ومعاليه ضمن ملفه المركزي."""
    class Relation(models.TextChoices):
        SPOUSE = "spouse", "زوج/زوجة"
        SON = "son", "ابن"
        DAUGHTER = "daughter", "ابنة"
        FATHER = "father", "والد"
        MOTHER = "mother", "والدة"
        OTHER = "other", "أخرى"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="family_members")
    full_name = models.CharField(max_length=180)
    relation = models.CharField(max_length=12, choices=Relation.choices)
    national_id = EncryptedCharField(max_length=512, blank=True)
    national_id_hash = models.CharField(max_length=64, blank=True, default="", editable=False, db_index=True)
    birth_date = models.DateField(null=True, blank=True)
    is_dependent = models.BooleanField(default=False)
    phone = models.CharField(max_length=40, blank=True)
    notes = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("relation", "full_name")
        indexes = [models.Index(fields=("employee", "relation"), name="hr_family_employee_idx")]

    def save(self, *args, **kwargs):
        self.national_id_hash = sensitive_value_hash(self.national_id)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "national_id" in update_fields:
            kwargs["update_fields"] = set(update_fields) | {"national_id_hash"}
        return super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.birth_date and self.birth_date > timezone.localdate():
            raise ValidationError({"birth_date": "تاريخ الميلاد لا يمكن أن يكون في المستقبل."})


class EmployeeContract(models.Model):
    """يحفظ نسخ عقود الموظف وتواريخ سريانها دون استبدال النسخ السابقة."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        ACTIVE = "active", "ساري"
        EXPIRED = "expired", "منتهي"
        CANCELLED = "cancelled", "ملغي"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="contracts")
    reference = models.CharField(max_length=50)
    contract_type = models.CharField(max_length=16, choices=Employee.ContractType.choices)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    basic_salary_snapshot = models.DecimalField(max_digits=18, decimal_places=4)
    currency = models.ForeignKey("companies.Currency", on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    document_name = models.CharField(max_length=255, blank=True)
    document_reference = models.CharField(max_length=500, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-start_date", "-id")
        constraints = [
            models.UniqueConstraint(fields=("employee", "reference"), name="uq_hr_contract_reference"),
            models.CheckConstraint(condition=Q(end_date__isnull=True) | Q(end_date__gte=models.F("start_date")), name="ck_hr_contract_dates"),
            models.CheckConstraint(condition=Q(basic_salary_snapshot__gte=0), name="ck_hr_contract_salary_nonnegative"),
        ]

    def clean(self):
        super().clean()
        if self.currency_id and self.employee_id and self.currency_id != self.employee.currency_id:
            raise ValidationError({"currency": "عملة العقد يجب أن تطابق عملة الموظف الأساسية."})
        if self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "تاريخ نهاية العقد يسبق تاريخ بدايته."})


class EmployeeEmploymentEvent(models.Model):
    """سجل زمني غير قابل للمحو للتعيين والنقل والترقية وتغيير الحالة وإنهاء الخدمة."""
    class EventType(models.TextChoices):
        HIRED = "hired", "تعيين"
        TRANSFER = "transfer", "نقل"
        PROMOTION = "promotion", "ترقية"
        STATUS_CHANGE = "status_change", "تغيير حالة"
        CONTRACT_CHANGE = "contract_change", "تغيير عقد"
        RESIGNED = "resigned", "استقالة"
        RETIRED = "retired", "إحالة للمعاش"
        TERMINATED = "terminated", "إنهاء خدمة"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="employment_events")
    event_type = models.CharField(max_length=20, choices=EventType.choices)
    effective_date = models.DateField()
    previous_branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_previous_employee_events")
    new_branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_new_employee_events")
    previous_department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_previous_employee_events")
    new_department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_new_employee_events")
    previous_position = models.ForeignKey(JobPosition, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_previous_employee_events")
    new_position = models.ForeignKey(JobPosition, null=True, blank=True, on_delete=models.PROTECT, related_name="hr_new_employee_events")
    previous_status = models.CharField(max_length=16, choices=Employee.Status.choices, blank=True)
    new_status = models.CharField(max_length=16, choices=Employee.Status.choices, blank=True)
    reason = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-effective_date", "-id")
        indexes = [models.Index(fields=("employee", "effective_date"), name="hr_emp_event_date_idx")]

    def clean(self):
        super().clean()
        for field in ("previous_branch", "new_branch"):
            value = getattr(self, field)
            if value and value.company_id != self.employee.company_id:
                raise ValidationError({field: "الفرع يجب أن يتبع شركة الموظف."})
        for field in ("previous_department", "new_department", "previous_position", "new_position"):
            value = getattr(self, field)
            if value and value.company_id != self.employee.company_id:
                raise ValidationError({field: "القيمة التنظيمية يجب أن تتبع شركة الموظف."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("سجل الحركة الوظيفية غير قابل للتعديل؛ أنشئ حركة تصحيح جديدة.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("لا يمكن حذف سجل الحركة الوظيفية للحفاظ على التاريخ الوظيفي.")



class EndOfServiceRuleSet(CompanyScopedModel):
    """إصدار مؤرخ لقواعد احتساب مكافأة نهاية الخدمة الخاصة بالشركة."""
    name = models.CharField(max_length=120)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    monthly_multiplier = models.DecimalField(max_digits=8, decimal_places=4, default=1)
    max_service_months = models.PositiveSmallIntegerField(default=20)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-effective_from",)
        constraints = [
            models.UniqueConstraint(
                fields=("company", "name", "effective_from"),
                name="uq_hr_eos_rule_version",
            ),
            models.CheckConstraint(
                condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")),
                name="ck_hr_eos_rule_dates",
            ),
            models.CheckConstraint(
                condition=Q(monthly_multiplier__gt=0) & Q(max_service_months__gt=0) & Q(max_service_months__lte=20),
                name="ck_hr_eos_rule_values",
            ),
        ]

    def clean(self):
        super().clean()
        if self.monthly_multiplier <= 0 or self.max_service_months < 1 or self.max_service_months > 20:
            raise ValidationError("معامل الاحتساب يجب أن يكون أكبر من صفر، والحد الأقصى لأشهر الخدمة بين 1 و20.")
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "تاريخ نهاية القاعدة يسبق تاريخ بدايتها."})

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old and self.settlements.exists():
                protected = ("company_id", "effective_from", "monthly_multiplier", "max_service_months")
                if any(getattr(old, field) != getattr(self, field) for field in protected):
                    raise ValidationError("قاعدة نهاية الخدمة مرتبطة بتسويات؛ أنشئ إصدارًا جديدًا بدل تعديل القاعدة القديمة.")
        return super().save(*args, **kwargs)


class EndOfServiceSettlement(models.Model):
    """تسوية نهاية خدمة محفوظة بلقطات مالية مستقلة عن تغييرات بيانات الموظف اللاحقة."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        PENDING = "pending", "بانتظار الاعتماد"
        APPROVED = "approved", "معتمدة"
        REJECTED = "rejected", "مرفوضة"
        PAID = "paid", "تم الصرف"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="end_of_service_settlements")
    rule_set = models.ForeignKey(EndOfServiceRuleSet, on_delete=models.PROTECT, related_name="settlements")
    service_start_date = models.DateField()
    service_end_date = models.DateField()
    service_months = models.PositiveIntegerField()
    eligible_months = models.PositiveSmallIntegerField()
    basic_salary_snapshot = models.DecimalField(max_digits=18, decimal_places=4)
    monthly_multiplier_snapshot = models.DecimalField(max_digits=8, decimal_places=4)
    max_service_months_snapshot = models.PositiveSmallIntegerField()
    base_entitlement = models.DecimalField(max_digits=18, decimal_places=4)
    leave_balance_days_snapshot = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    leave_daily_divisor_snapshot = models.DecimalField(max_digits=8, decimal_places=4, default=30)
    leave_cash_snapshot = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    outstanding_loans_snapshot = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    additional_entitlements = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    deductions = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    net_amount = models.DecimalField(max_digits=18, decimal_places=4)
    currency = models.ForeignKey("companies.Currency", on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    custody_cleared = models.BooleanField(default=False, verbose_name="تم إخلاء العهدة")
    custody_clearance_notes = models.TextField(blank=True)
    custody_cleared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="cleared_hr_custodies")
    custody_cleared_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField()
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="created_eos_settlements")
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="approved_eos_settlements")
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="paid_eos_settlements")
    paid_at = models.DateTimeField(null=True, blank=True)
    treasury_transaction = models.OneToOneField("treasury.TreasuryTransaction", null=True, blank=True, on_delete=models.PROTECT, related_name="end_of_service_settlement")
    settlement_expense_account = models.ForeignKey("accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT, related_name="end_of_service_expenses")
    settlement_payable_account = models.ForeignKey("accounting.ChartOfAccount", null=True, blank=True, on_delete=models.PROTECT, related_name="end_of_service_payables")
    settlement_journal_entry = models.OneToOneField("accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="end_of_service_settlement")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-service_end_date", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=("employee", "service_end_date"),
                condition=~Q(status="rejected"),
                name="uq_hr_eos_employee_end_date",
            ),
            models.CheckConstraint(
                condition=Q(service_end_date__gte=models.F("service_start_date")),
                name="ck_hr_eos_service_dates",
            ),
            models.CheckConstraint(
                condition=Q(basic_salary_snapshot__gte=0)
                & Q(monthly_multiplier_snapshot__gt=0)
                & Q(base_entitlement__gte=0)
                & Q(leave_balance_days_snapshot__gte=0)
                & Q(leave_daily_divisor_snapshot__gt=0)
                & Q(leave_cash_snapshot__gte=0)
                & Q(outstanding_loans_snapshot__gte=0)
                & Q(additional_entitlements__gte=0)
                & Q(deductions__gte=0)
                & Q(net_amount__gt=0),
                name="ck_hr_eos_amounts_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=("employee", "status"), name="hr_eos_employee_status_idx")]

    def clean(self):
        super().clean()
        if self.rule_set_id and self.rule_set.company_id != self.employee.company_id:
            raise ValidationError({"rule_set": "قاعدة نهاية الخدمة يجب أن تتبع شركة الموظف."})
        if self.currency_id and self.currency_id != self.employee.currency_id:
            raise ValidationError({"currency": "عملة التسوية يجب أن تطابق عملة الموظف."})
        if self.service_start_date != self.employee.hire_date:
            raise ValidationError({"service_start_date": "بداية الخدمة يجب أن تطابق تاريخ تعيين الموظف."})
        if self.service_end_date < self.service_start_date:
            raise ValidationError({"service_end_date": "تاريخ نهاية الخدمة يسبق تاريخ التعيين."})
        if self.eligible_months != min(self.service_months, self.max_service_months_snapshot):
            raise ValidationError({"eligible_months": "الأشهر المحتسبة يجب ألا تتجاوز مدة الخدمة أو الحد الأقصى في القاعدة."})
        expected = (self.basic_salary_snapshot * self.eligible_months * self.monthly_multiplier_snapshot).quantize(Decimal("0.0001"))
        if self.base_entitlement != expected:
            raise ValidationError({"base_entitlement": "قيمة الاستحقاق الأساسي لا تطابق لقطات الراتب والأشهر ومعامل القاعدة."})
        expected_leave_cash = (
            self.basic_salary_snapshot / self.leave_daily_divisor_snapshot
            * self.leave_balance_days_snapshot
        ).quantize(Decimal("0.0001"))
        if self.leave_cash_snapshot != expected_leave_cash:
            raise ValidationError({"leave_cash_snapshot": "مقابل رصيد الإجازة لا يطابق الراتب ومقسم اليوم والأيام المحفوظة."})
        expected_net = (
            self.base_entitlement + self.leave_cash_snapshot + self.additional_entitlements
            - self.deductions - self.outstanding_loans_snapshot
        )
        if self.net_amount != expected_net:
            raise ValidationError({"net_amount": "صافي التسوية لا يساوي الاستحقاقات بعد خصم السلف والخصومات."})
        if self.net_amount <= 0:
            raise ValidationError({"net_amount": "صافي التسوية يجب أن يكون أكبر من صفر حتى يمكن صرفها."})
        for field, expected_nature in (("settlement_expense_account", "expense"), ("settlement_payable_account", "liability")):
            account = getattr(self, field, None)
            if account and (account.company_id != self.employee.company_id or account.nature != expected_nature or not account.is_active or account.is_group or not account.allow_posting):
                raise ValidationError({field: "الحساب المحاسبي يجب أن يكون نشطًا وتفصيليًا وصالحًا لطبيعة الحساب ويتبع شركة الموظف."})
        if self.settlement_journal_entry_id and (
            self.settlement_journal_entry.company_id != self.employee.company_id
            or self.settlement_journal_entry.branch_id != self.employee.branch_id
            or self.settlement_journal_entry.status != "posted"
        ):
            raise ValidationError({"settlement_journal_entry": "قيد إثبات الاستحقاق يجب أن يكون مرحلًا ويتبع شركة وفرع الموظف."})

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old:
                allowed_transitions = {
                    self.Status.DRAFT: {self.Status.DRAFT, self.Status.PENDING},
                    self.Status.PENDING: {self.Status.PENDING, self.Status.APPROVED, self.Status.REJECTED},
                    self.Status.APPROVED: {self.Status.APPROVED, self.Status.PAID},
                    self.Status.REJECTED: {self.Status.REJECTED},
                    self.Status.PAID: {self.Status.PAID},
                }
                if self.status not in allowed_transitions.get(old.status, {old.status}):
                    raise ValidationError("انتقال حالة التسوية غير مسموح؛ اتبع دورة الاعتماد والصرف المعتمدة.")
                if old.status in (self.Status.APPROVED, self.Status.PAID):
                    protected = (
                        "employee_id", "rule_set_id", "service_start_date", "service_end_date",
                        "service_months", "eligible_months", "basic_salary_snapshot",
                        "monthly_multiplier_snapshot", "max_service_months_snapshot",
                        "base_entitlement", "leave_balance_days_snapshot",
                        "leave_daily_divisor_snapshot", "leave_cash_snapshot",
                        "outstanding_loans_snapshot", "additional_entitlements",
                        "deductions", "net_amount", "currency_id",
                    )
                    if any(getattr(old, field) != getattr(self, field) for field in protected):
                        raise ValidationError("التسوية المعتمدة أو المصروفة غير قابلة للتعديل؛ استخدم إجراء تصحيح موثق.")
                    linked_financial_fields = ("settlement_expense_account_id", "settlement_payable_account_id", "settlement_journal_entry_id")
                    if any(getattr(old, field) is not None and getattr(old, field) != getattr(self, field) for field in linked_financial_fields):
                        raise ValidationError("روابط القيد المحاسبي للتسوية لا يمكن استبدالها بعد إنشائها.")
                if self.status == self.Status.APPROVED and (not self.approved_by_id or not self.approved_at):
                    raise ValidationError("اعتماد التسوية يتطلب تسجيل المعتمد وتاريخ الاعتماد.")
                if self.status == self.Status.PAID and (
                    not self.paid_by_id or not self.paid_at or not self.treasury_transaction_id
                    or self.treasury_transaction.status != "posted"
                    or not self.settlement_journal_entry_id
                    or self.settlement_journal_entry.status != "posted"
                ):
                    raise ValidationError("إتمام الصرف يتطلب سند خزينة مرحّلًا وبيانات منفذ الصرف وتاريخه.")
        return super().save(*args, **kwargs)


class EmployeeInsuranceEvent(models.Model):
    """سجل تاريخي غير قابل للمحو لاشتراك الموظف وأجره التأميني وحالته."""
    class Action(models.TextChoices):
        ENROLLED = "enrolled", "اشتراك"
        WAGE_CHANGED = "wage_changed", "تعديل الأجر التأميني"
        SUSPENDED = "suspended", "إيقاف مؤقت"
        REACTIVATED = "reactivated", "إعادة تفعيل"
        WITHDRAWN = "withdrawn", "استبعاد نهائي"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="insurance_events")
    action = models.CharField(max_length=16, choices=Action.choices)
    effective_date = models.DateField()
    insurance_wage_snapshot = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-effective_date", "-id")
        constraints = [models.CheckConstraint(condition=Q(insurance_wage_snapshot__gte=0), name="ck_hr_ins_event_wage_nonnegative")]
        indexes = [models.Index(fields=("employee", "effective_date"), name="hr_ins_event_date_idx")]

    def clean(self):
        super().clean()
        if self.effective_date < self.employee.hire_date:
            raise ValidationError({"effective_date": "تاريخ الحركة التأمينية يسبق تاريخ تعيين الموظف."})
        if self.insurance_wage_snapshot < 0:
            raise ValidationError({"insurance_wage_snapshot": "الأجر التأميني لا يمكن أن يكون سالبًا."})
        if self.action in (self.Action.ENROLLED, self.Action.WAGE_CHANGED, self.Action.REACTIVATED) and self.insurance_wage_snapshot <= 0:
            raise ValidationError({"insurance_wage_snapshot": "يجب إدخال أجر تأميني أكبر من صفر لهذه الحركة."})

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValidationError("سجل التأمينات تاريخي وغير قابل للتعديل؛ سجل حركة تصحيح جديدة.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("لا يمكن حذف حركة من سجل التأمينات.")


class EmployeeBenefit(models.Model):
    """مزايا الموظف وتكلفتها على الشركة وحصة الموظف مع فترة سريان."""
    class BenefitType(models.TextChoices):
        HEALTH = "health", "رعاية طبية"
        LIFE = "life", "تأمين حياة"
        TRANSPORT = "transport", "انتقالات"
        MEALS = "meals", "وجبات"
        HOUSING = "housing", "سكن"
        OTHER = "other", "أخرى"

    class Status(models.TextChoices):
        ACTIVE = "active", "سارية"
        SUSPENDED = "suspended", "موقوفة"
        ENDED = "ended", "منتهية"

    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="benefits")
    benefit_type = models.CharField(max_length=12, choices=BenefitType.choices)
    name = models.CharField(max_length=160)
    provider = models.CharField(max_length=160, blank=True)
    policy_reference = models.CharField(max_length=100, blank=True)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    monthly_company_cost = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    monthly_employee_share = models.DecimalField(max_digits=18, decimal_places=4, default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-effective_from", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")), name="ck_hr_benefit_dates"),
            models.CheckConstraint(condition=Q(monthly_company_cost__gte=0) & Q(monthly_employee_share__gte=0), name="ck_hr_benefit_amounts_nonnegative"),
        ]
        indexes = [models.Index(fields=("employee", "status", "effective_from"), name="hr_benefit_employee_status_idx")]

    def clean(self):
        super().clean()
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "تاريخ انتهاء الميزة يسبق تاريخ بدايتها."})
        if self.monthly_company_cost < 0 or self.monthly_employee_share < 0:
            raise ValidationError("تكلفة الميزة وحصة الموظف لا يمكن أن تكونا سالبتين.")


class SalaryIncreaseDecision(CompanyScopedModel):
    """قرار زيادة جماعي مع معاينة واعتماد وتطبيق ذري على الموظفين."""
    class Method(models.TextChoices):
        PERCENTAGE = "percentage", "نسبة مئوية"
        FIXED = "fixed", "مبلغ ثابت"

    class Scope(models.TextChoices):
        ALL = "all", "كل الموظفين"
        PERMANENT = "permanent", "المثبتون فقط"
        COMPREHENSIVE_REWARD = "comprehensive_reward", "المكافأة الشاملة فقط"
        TEMPORARY = "temporary", "المؤقتون فقط"
        DEPARTMENT = "department", "إدارة أو قسم"
        SELECTED = "selected", "موظفون محددون"

    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        APPROVED = "approved", "معتمد"
        APPLIED = "applied", "مطبق"

    number = models.CharField(max_length=50)
    issued_on = models.DateField()
    effective_month = models.DateField(help_text="يجب أن يكون أول يوم من شهر التطبيق.")
    method = models.CharField(max_length=16, choices=Method.choices)
    value = models.DecimalField(max_digits=18, decimal_places=4)
    scope = models.CharField(max_length=24, choices=Scope.choices, default=Scope.ALL)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name="salary_increase_decisions")
    employee_ids = models.JSONField(default=list, blank=True)
    excluded_employee_ids = models.JSONField(default=list, blank=True)
    reason = models.TextField()
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="salary_increase_decisions_created")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="salary_increase_decisions_approved")
    applied_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="salary_increase_decisions_applied")
    approved_at = models.DateTimeField(null=True, blank=True)
    applied_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-effective_month", "-id")
        constraints = [
            models.UniqueConstraint(fields=("company", "number"), name="uq_hr_salary_increase_number"),
            models.CheckConstraint(condition=Q(value__gt=0), name="ck_hr_salary_increase_positive"),
        ]
        indexes = [models.Index(fields=("company", "effective_month", "status"), name="hr_salary_raise_scope_idx")]

    def clean(self):
        super().clean()
        if self.effective_month and self.effective_month.day != 1:
            raise ValidationError({"effective_month": "حدد شهر التطبيق باختيار اليوم الأول من الشهر."})
        if self.value is not None and self.value <= 0:
            raise ValidationError({"value": "قيمة الزيادة يجب أن تكون أكبر من صفر."})
        if self.department_id and self.department.company_id != self.company_id:
            raise ValidationError({"department": "القسم يجب أن يتبع نفس الشركة."})
        if self.scope == self.Scope.DEPARTMENT and not self.department_id:
            raise ValidationError({"department": "حدد القسم المطلوب تطبيق الزيادة عليه."})
        if self.scope == self.Scope.SELECTED and not self.employee_ids:
            raise ValidationError({"employee_ids": "حدد موظفًا واحدًا على الأقل."})
        if not isinstance(self.employee_ids, list) or not isinstance(self.excluded_employee_ids, list):
            raise ValidationError("قوائم الموظفين غير صحيحة.")
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old and old.status in (self.Status.APPROVED, self.Status.APPLIED):
                immutable = ("company_id", "number", "issued_on", "effective_month", "method", "value",
                             "scope", "department_id", "employee_ids", "excluded_employee_ids", "reason", "notes")
                if any(getattr(old, field) != getattr(self, field) for field in immutable):
                    raise ValidationError("لا يمكن تعديل بيانات قرار معتمد أو مطبق.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class SalaryIncreaseLine(models.Model):
    """لقطة تفصيلية غير قابلة للتغيير لقيمة الزيادة لكل موظف."""
    decision = models.ForeignKey(SalaryIncreaseDecision, on_delete=models.PROTECT, related_name="lines")
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="salary_increase_lines")
    previous_salary = models.DecimalField(max_digits=18, decimal_places=4)
    increase_amount = models.DecimalField(max_digits=18, decimal_places=4)
    new_salary = models.DecimalField(max_digits=18, decimal_places=4)
    salary_history = models.OneToOneField(EmployeeSalaryHistory, null=True, blank=True, on_delete=models.PROTECT, related_name="increase_line")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("employee__code",)
        constraints = [
            models.UniqueConstraint(fields=("decision", "employee"), name="uq_hr_salary_raise_employee"),
            models.CheckConstraint(condition=Q(previous_salary__gte=0) & Q(increase_amount__gt=0) & Q(new_salary__gte=0), name="ck_hr_salary_raise_line_amounts"),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old:
                immutable = (
                    "decision_id", "employee_id", "previous_salary",
                    "increase_amount", "new_salary",
                )
                if any(getattr(old, field) != getattr(self, field) for field in immutable):
                    raise ValidationError("تفاصيل قرار الزيادة غير قابلة للتعديل.")
                if old.salary_history_id and old.salary_history_id != self.salary_history_id:
                    raise ValidationError("ارتباط سجل الراتب بتفاصيل القرار لا يمكن تغييره.")
                if not old.salary_history_id and self.salary_history_id:
                    if self.salary_history.employee_id != self.employee_id:
                        raise ValidationError("سجل الراتب لا يخص الموظف المحدد في تفاصيل القرار.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("لا يمكن حذف تفاصيل قرار الزيادة للحفاظ على الأثر التاريخي.")
