"""نماذج دليل الحسابات والأدوار المحاسبية والأكواد الضريبية ومراكز التكلفة وقيود اليومية."""

from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from companies.models import Branch, Company, CompanyActivity, Currency, FiscalYear


class ChartOfAccount(models.Model):
    """يمثل حسابًا في دليل حسابات الشركة مع طبيعته وتسلسله."""
    class Nature(models.TextChoices):
        ASSET = "asset", "أصول"
        LIABILITY = "liability", "التزامات"
        EQUITY = "equity", "حقوق ملكية"
        REVENUE = "revenue", "إيرادات"
        EXPENSE = "expense", "مصروفات"

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="accounts")
    code = models.CharField(max_length=40)
    name_ar = models.CharField(max_length=180)
    name_en = models.CharField(max_length=180, blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    nature = models.CharField(max_length=12, choices=Nature.choices)
    is_group = models.BooleanField(default=False)
    allow_posting = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("code",)
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="uq_account_company_code")]
        indexes = [models.Index(fields=("company", "nature", "is_active"))]
        verbose_name = "حساب"
        verbose_name_plural = "دليل الحسابات"

    def clean(self):
        super().clean()
        if self.parent_id:
            if self.parent.company_id != self.company_id:
                raise ValidationError({"parent": "الحساب الأب يجب أن يتبع نفس الشركة."})
            if self.parent_id == self.pk:
                raise ValidationError({"parent": "لا يمكن أن يكون الحساب أبًا لنفسه."})
            visited = set()
            node = self.parent
            while node is not None:
                if node.pk == self.pk:
                    raise ValidationError({"parent": "لا يمكن أن يكون الحساب تابعًا لأحد أبنائه."})
                if node.pk in visited:
                    raise ValidationError({"parent": "يوجد تسلسل أبوة دائري في دليل الحسابات."})
                visited.add(node.pk)
                node = node.parent
            if not self.parent.is_group:
                raise ValidationError({"parent": "يجب اختيار حساب تجميعي كحساب أب."})
        if self.is_group and self.allow_posting:
            raise ValidationError({"allow_posting": "الحساب التجميعي لا يقبل الترحيل المباشر."})

    def __str__(self):
        return f"{self.code} - {self.name_ar}"


class AccountRole(models.Model):
    """يربط وظيفة محاسبية بحساب الشركة بدل الاعتماد على كود ثابت."""
    class Role(models.TextChoices):
        CASH = "cash", "النقدية"
        BANK = "bank", "البنوك"
        ACCOUNTS_RECEIVABLE = "accounts_receivable", "العملاء"
        ACCOUNTS_PAYABLE = "accounts_payable", "الموردون"
        INVENTORY = "inventory", "المخزون"
        SALES = "sales", "المبيعات"
        SALES_RETURNS = "sales_returns", "مردودات المبيعات"
        COGS = "cogs", "تكلفة المبيعات"
        OPERATING_EXPENSE = "operating_expense", "المصروفات التشغيلية"
        VAT_INPUT = "vat_input", "ضريبة القيمة المضافة - مدخلات"
        VAT_OUTPUT = "vat_output", "ضريبة القيمة المضافة - مخرجات"
        VAT_PAYABLE = "vat_payable", "ضريبة قيمة مضافة مستحقة للسداد"
        EMPLOYEE_INSURANCE_PAYABLE = "employee_insurance_payable", "حصة الموظف من التأمينات المستحقة"
        PAYROLL_TAX_PAYABLE = "payroll_tax_payable", "ضريبة المرتبات المستحقة"
        EMPLOYER_INSURANCE_PAYABLE = "employer_insurance_payable", "حصة الشركة من التأمينات المستحقة"
        EMPLOYER_INSURANCE_EXPENSE = "employer_insurance_expense", "مصروف حصة الشركة في التأمينات"
        RETAINED_EARNINGS = "retained_earnings", "الأرباح المحتجزة"
        PAYROLL_EXPENSE = "payroll_expense", "مصروف المرتبات"
        PAYROLL_PAYABLE = "payroll_payable", "مرتبات مستحقة"
        GOODS_RECEIVED_NOT_INVOICED = "goods_received_not_invoiced", "بضاعة مستلمة غير مفوترة"
        INVENTORY_ADJUSTMENT_GAIN = "inventory_adjustment_gain", "أرباح تسوية المخزون"
        INVENTORY_ADJUSTMENT_LOSS = "inventory_adjustment_loss", "خسائر تسوية المخزون"
        INTER_BRANCH_CLEARING = "inter_branch_clearing", "حساب تسوية بين الفروع"
        REALIZED_FX_GAIN = "realized_fx_gain", "أرباح فروق عملة محققة"
        REALIZED_FX_LOSS = "realized_fx_loss", "خسائر فروق عملة محققة"
        UNREALIZED_FX_GAIN = "unrealized_fx_gain", "أرباح فروق عملة غير محققة"
        UNREALIZED_FX_LOSS = "unrealized_fx_loss", "خسائر فروق عملة غير محققة"

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="account_roles")
    role = models.CharField(max_length=32, choices=Role.choices)
    account = models.ForeignKey(ChartOfAccount, on_delete=models.PROTECT, related_name="role_assignments")
    activity = models.ForeignKey(
        CompanyActivity, null=True, blank=True, on_delete=models.PROTECT,
        related_name="account_role_assignments",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("company", "role"), condition=Q(activity__isnull=True),
                name="uq_account_role_company",
            ),
            models.UniqueConstraint(
                fields=("company", "role", "activity"), condition=Q(activity__isnull=False),
                name="uq_acct_role_co_activity",
            ),
        ]
        verbose_name = "ربط دور حسابي"
        verbose_name_plural = "أدوار الحسابات"

    def clean(self):
        super().clean()
        if self.activity_id and (
            self.activity.company_id != self.company_id or not self.activity.is_active
        ):
            raise ValidationError({"activity": "النشاط يجب أن يكون مفعّلًا ويتبع نفس الشركة."})
        if self.account_id and self.account.company_id != self.company_id:
            raise ValidationError({"account": "الحساب المختار لا يتبع نفس الشركة."})
        if self.account_id and (self.account.is_group or not self.account.allow_posting):
            raise ValidationError({"account": "يجب ربط الدور بحساب تفصيلي قابل للترحيل."})


class TaxCode(models.Model):
    """يعرّف المعالجة الضريبية وفترة سريانها ونطاق استخدامها."""
    class Category(models.TextChoices):
        STANDARD = "standard", "خاضع بالنسبة القياسية"
        ZERO_RATED = "zero_rated", "نسبة صفرية"
        EXEMPT = "exempt", "معفى"
        OUT_OF_SCOPE = "out_of_scope", "خارج النطاق"
        REVERSE_CHARGE = "reverse_charge", "احتساب عكسي"

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tax_codes")
    country = models.CharField(max_length=2, choices=Company.Country.choices)
    code = models.CharField(max_length=32)
    name_ar = models.CharField(max_length=160)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.STANDARD)
    rate = models.DecimalField(max_digits=7, decimal_places=4, default=0)
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    input_tax_recoverable = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("code", "effective_from")
        constraints = [
            models.UniqueConstraint(fields=("company", "code", "effective_from"), name="uq_tax_code_company_start"),
            models.CheckConstraint(condition=Q(rate__gte=0) & Q(rate__lte=100), name="ck_tax_code_rate_range"),
            models.CheckConstraint(condition=Q(effective_to__isnull=True) | Q(effective_to__gte=models.F("effective_from")), name="ck_tax_code_effective_dates"),
        ]
        indexes = [models.Index(fields=("company", "country", "is_active"), name="acct_tax_company_active_idx")]

    def clean(self):
        super().clean()
        if self.company_id and self.country != self.company.country:
            raise ValidationError({"country": "بلد الضريبة يجب أن يطابق بلد الشركة."})
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValidationError({"effective_to": "تاريخ انتهاء الضريبة يجب ألا يسبق تاريخ بدايتها."})
        if self.category in (self.Category.ZERO_RATED, self.Category.EXEMPT, self.Category.OUT_OF_SCOPE) and self.rate != 0:
            raise ValidationError({"rate": "هذه الفئة يجب أن تكون بنسبة صفر."})
        if self.category == self.Category.STANDARD and self.rate <= 0:
            raise ValidationError({"rate": "أدخل نسبة موجبة للفئة القياسية."})

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).first()
            if old and (old.sales_invoice_lines.exists() or old.purchase_invoice_lines.exists()):
                protected = (
                    "company_id", "country", "code", "name_ar", "category", "rate",
                    "effective_from", "input_tax_recoverable",
                )
                if any(getattr(old, field) != getattr(self, field) for field in protected):
                    raise ValidationError("كود الضريبة مستخدم في فواتير؛ لا يمكن تغيير بياناته التاريخية. أنشئ إصدارًا جديدًا.")
                if old.effective_to != self.effective_to:
                    if self.effective_to is None or (old.effective_to and self.effective_to > old.effective_to):
                        raise ValidationError("يمكن إغلاق فترة كود مستخدم أو تقصيرها فقط؛ لا يمكن إعادة فتحها أو تمديدها.")
                    future_sales = old.sales_invoice_lines.filter(invoice__invoice_date__gt=self.effective_to).exists()
                    future_purchases = old.purchase_invoice_lines.filter(invoice__invoice_date__gt=self.effective_to).exists()
                    if future_sales or future_purchases:
                        raise ValidationError("توجد فواتير بعد تاريخ الإغلاق المقترح؛ لا يمكن تغيير سريانها بأثر رجعي. استخدم إجراء تسوية ضريبية معتمد.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.sales_invoice_lines.exists() or self.purchase_invoice_lines.exists():
            raise ValidationError("لا يمكن حذف كود ضريبي مرتبط بفواتير؛ عطّله فقط.")
        return super().delete(*args, **kwargs)


class CostCenter(models.Model):
    """يمثل مركز تكلفة لتحليل المصروفات والإيرادات."""
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="cost_centers")
    code = models.CharField(max_length=32)
    name_ar = models.CharField(max_length=160)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("code",)
        constraints = [models.UniqueConstraint(fields=("company", "code"), name="uq_cost_center_company_code")]

    def clean(self):
        super().clean()
        if self.parent_id and self.parent.company_id != self.company_id:
            raise ValidationError({"parent": "مركز التكلفة الأب يجب أن يتبع نفس الشركة."})
        if self.parent_id:
            visited = set()
            node = self.parent
            while node is not None:
                if self.pk and node.pk == self.pk:
                    raise ValidationError({"parent": "لا يمكن أن يكون مركز التكلفة تابعًا لأحد أبنائه."})
                if node.pk in visited:
                    raise ValidationError({"parent": "يوجد تسلسل أبوة دائري في مراكز التكلفة."})
                visited.add(node.pk)
                node = node.parent


class JournalEntry(models.Model):
    """يمثل رأس قيد اليومية وحالته ومصدره والفترة المالية."""
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        POSTED = "posted", "مرحّل"
        REVERSED = "reversed", "معكوس"

    class Source(models.TextChoices):
        MANUAL = "manual", "يدوي"
        ACCRUAL = "accrual", "تسوية دورية"
        SALES = "sales", "مبيعات"
        PURCHASES = "purchases", "مشتريات"
        PAYROLL = "payroll", "مرتبات"
        INVENTORY = "inventory", "مخزون"
        ASSETS = "assets", "أصول ثابتة"
        OPENING = "opening", "افتتاحي"
        CLOSING = "closing", "إقفال"
        FX_REVALUATION = "fx_revaluation", "إعادة تقييم عملة"

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="journal_entries")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="journal_entries")
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="journal_entries")
    entry_number = models.CharField(max_length=40)
    entry_date = models.DateField()
    description = models.CharField(max_length=500)
    source_type = models.CharField(max_length=16, choices=Source.choices, default=Source.MANUAL)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    reversal_of = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversal_entry")
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="created_journals")
    created_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="posted_journals")
    posted_at = models.DateTimeField(null=True, blank=True)
    reversed_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_journals")
    reversed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-entry_date", "-entry_number")
        constraints = [models.UniqueConstraint(fields=("company", "fiscal_year", "entry_number"), name="uq_journal_number_year")]
        indexes = [
            models.Index(fields=("company", "entry_date", "status")),
            models.Index(
                fields=("company", "branch", "entry_date"),
                include=("source_type",),
                condition=Q(status__in=("posted", "reversed")),
                name="je_posted_branch_date_idx",
            ),
            models.Index(
                fields=("company", "branch", "-entry_date", "-entry_number"),
                include=("status",),
                name="je_company_branch_order_idx",
            ),
            models.Index(
                fields=("company", "branch", "-entry_date", "-id"),
                include=("status",),
                name="je_company_branch_cursor_idx",
            ),
        ]
        verbose_name = "قيد يومية"
        verbose_name_plural = "قيود اليومية"

    def clean(self):
        super().clean()
        if self.branch_id and self.branch.company_id != self.company_id:
            raise ValidationError({"branch": "الفرع يجب أن يتبع نفس الشركة."})
        if self.fiscal_year_id and self.fiscal_year.company_id != self.company_id:
            raise ValidationError({"fiscal_year": "السنة المالية يجب أن تتبع نفس الشركة."})
        if self.reversal_of_id:
            if self.reversal_of.company_id != self.company_id:
                raise ValidationError({"reversal_of": "القيد الأصلي يجب أن يتبع نفس الشركة."})
            if self.reversal_of.reversal_of_id:
                raise ValidationError({"reversal_of": "لا يمكن عكس قيد عكسي."})
            if self.reversal_of.status != self.Status.POSTED:
                raise ValidationError({"reversal_of": "يمكن عكس قيد مرحّل فقط."})
        if self.status != self.Status.DRAFT and self.pk:
            old = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if old in (self.Status.POSTED, self.Status.REVERSED):
                raise ValidationError("القيد المرحّل غير قابل للتعديل.")

    def save(self, *args, **kwargs):
        if self.pk:
            previous = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if previous in (self.Status.POSTED, self.Status.REVERSED):
                raise ValidationError("القيد المرحّل أو المعكوس غير قابل للتعديل.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status != self.Status.DRAFT:
            raise ValidationError("لا يمكن حذف قيد مرحّل أو معكوس.")
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f"{self.entry_number} - {self.entry_date}"


class JournalLine(models.Model):
    """يمثل سطرًا مدينًا أو دائنًا تابعًا لقيد اليومية."""
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(ChartOfAccount, on_delete=models.PROTECT, related_name="journal_lines")
    description = models.CharField(max_length=300, blank=True)
    debit = models.DecimalField(max_digits=20, decimal_places=4, default=0)
    credit = models.DecimalField(max_digits=20, decimal_places=4, default=0)
    # Optional FX snapshot; debit/credit always remain in company base currency.
    transaction_currency = models.ForeignKey(Currency, null=True, blank=True, on_delete=models.PROTECT, related_name="journal_lines")
    transaction_amount = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True)
    exchange_rate = models.DecimalField(max_digits=20, decimal_places=10, null=True, blank=True)
    exchange_rate_date = models.DateField(null=True, blank=True)
    cost_center = models.ForeignKey(CostCenter, null=True, blank=True, on_delete=models.PROTECT, related_name="journal_lines")

    class Meta:
        ordering = ("id",)
        constraints = [
            models.CheckConstraint(condition=Q(debit__gte=0) & Q(credit__gte=0), name="ck_journal_line_nonnegative"),
            models.CheckConstraint(condition=(Q(debit__gt=0, credit=0) | Q(credit__gt=0, debit=0)), name="ck_journal_line_one_side"),
        ]
        indexes = [
            models.Index(fields=("entry", "account"), include=("debit", "credit"), name="jl_entry_acct_cover_idx"),
            models.Index(fields=("account", "entry"), include=("debit", "credit"), name="jl_acct_entry_cover_idx"),
        ]

    def save(self, *args, **kwargs):
        if self.entry_id and self.entry.status != JournalEntry.Status.DRAFT:
            raise ValidationError("لا يمكن تعديل سطور قيد مرحّل أو معكوس.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.entry.status != JournalEntry.Status.DRAFT:
            raise ValidationError("لا يمكن حذف سطور قيد مرحّل أو معكوس.")
        return super().delete(*args, **kwargs)

    def validate_currency_snapshot(self, entry_date=None, company=None):
        """Validate FX evidence; GL debit/credit remain in company base currency."""
        values = (self.transaction_currency_id, self.transaction_amount, self.exchange_rate, self.exchange_rate_date)
        if not any(value is not None for value in values):
            return
        if any(value is None for value in values):
            raise ValidationError("بيانات العملة الأجنبية غير مكتملة؛ العملة والمبلغ والسعر وتاريخ السعر مطلوبة معًا.")
        if self.transaction_amount <= 0 or self.exchange_rate <= 0:
            raise ValidationError("مبلغ العملة وسعر الصرف يجب أن يكونا أكبر من صفر.")
        company = company or (self.entry.company if self.entry_id else None)
        entry_date = entry_date or (self.entry.entry_date if self.entry_id else None)
        if company is None or entry_date is None:
            raise ValidationError("لا يمكن التحقق من بيانات العملة قبل ربط السطر بقيد.")
        if not self.transaction_currency.is_active:
            raise ValidationError("عملة السطر موقوفة.")
        if self.exchange_rate_date > entry_date:
            raise ValidationError("تاريخ سعر الصرف لا يجوز أن يكون بعد تاريخ القيد.")
        if self.transaction_currency_id == company.base_currency_id:
            if self.exchange_rate != Decimal("1"):
                raise ValidationError("سعر العملة الأساسية يجب أن يساوي 1.")
        else:
            from companies.models import ExchangeRate
            approved_rate = ExchangeRate.objects.filter(
                company=company,
                currency_id=self.transaction_currency_id,
                rate_date=self.exchange_rate_date,
            ).first()
            if approved_rate is None:
                raise ValidationError("تاريخ سعر الصرف لا يشير إلى سجل سعر معتمد للشركة والعملة.")
            if approved_rate.rate != self.exchange_rate:
                raise ValidationError("سعر الصرف المثبّت لا يطابق سجل السعر المعتمد في نفس التاريخ.")
        base_amount = self.debit if self.debit > 0 else self.credit
        currency_places = company.base_currency.decimal_places
        quantum = Decimal("1").scaleb(-currency_places)
        expected = (self.transaction_amount * self.exchange_rate).quantize(quantum, rounding=ROUND_HALF_UP)
        if expected != base_amount:
            raise ValidationError(f"القيمة بالعملة الأساسية ({base_amount}) لا تطابق مبلغ العملة × سعر الصرف ({expected}).")

    def clean(self):
        super().clean()
        if self.entry_id and self.account_id and self.entry.company_id != self.account.company_id:
            raise ValidationError({"account": "الحساب يجب أن يتبع نفس شركة القيد."})
        if self.cost_center_id and self.entry_id and self.cost_center.company_id != self.entry.company_id:
            raise ValidationError({"cost_center": "مركز التكلفة يجب أن يتبع نفس الشركة."})
        self.validate_currency_snapshot()


class FxSubledgerRevaluation(models.Model):
    """Period-end revaluation of one open foreign-currency AR or AP invoice."""
    company = models.ForeignKey("companies.Company", on_delete=models.PROTECT, related_name="fx_subledger_revaluations")
    sales_invoice = models.ForeignKey(
        "sales.SalesInvoice", null=True, blank=True, on_delete=models.PROTECT,
        related_name="fx_revaluations",
    )
    purchase_invoice = models.ForeignKey(
        "purchasing.PurchaseInvoice", null=True, blank=True, on_delete=models.PROTECT,
        related_name="fx_revaluations",
    )
    revaluation_date = models.DateField()
    rate_date = models.DateField()
    rate = models.DecimalField(max_digits=20, decimal_places=10)
    foreign_balance = models.DecimalField(max_digits=20, decimal_places=4)
    previous_carrying_amount = models.DecimalField(max_digits=20, decimal_places=4)
    new_carrying_amount = models.DecimalField(max_digits=20, decimal_places=4)
    difference = models.DecimalField(max_digits=20, decimal_places=4)
    journal_entry = models.OneToOneField(
        "accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT,
        related_name="fx_subledger_revaluation",
    )
    created_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT,
        related_name="created_fx_subledger_revaluations",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-revaluation_date", "-id")
        constraints = [
            models.CheckConstraint(
                condition=(Q(sales_invoice__isnull=False, purchase_invoice__isnull=True)
                           | Q(sales_invoice__isnull=True, purchase_invoice__isnull=False)),
                name="ck_fx_subledger_one_invoice",
            ),
            models.UniqueConstraint(
                fields=("sales_invoice", "revaluation_date"),
                condition=Q(sales_invoice__isnull=False),
                name="uq_fx_ar_revaluation_date",
            ),
            models.UniqueConstraint(
                fields=("purchase_invoice", "revaluation_date"),
                condition=Q(purchase_invoice__isnull=False),
                name="uq_fx_ap_revaluation_date",
            ),
            models.CheckConstraint(condition=Q(rate__gt=0), name="ck_fx_subledger_rate_positive"),
            models.CheckConstraint(condition=Q(foreign_balance__gte=0), name="ck_fx_subledger_foreign_nonnegative"),
            models.CheckConstraint(condition=Q(previous_carrying_amount__gte=0), name="ck_fx_subledger_previous_nonnegative"),
            models.CheckConstraint(condition=Q(new_carrying_amount__gte=0), name="ck_fx_subledger_new_nonnegative"),
        ]
        indexes = [
            models.Index(fields=("company", "revaluation_date"), name="fx_subledger_co_date_idx"),
        ]

    def clean(self):
        super().clean()
        if bool(self.sales_invoice_id) == bool(self.purchase_invoice_id):
            raise ValidationError("إعادة التقييم يجب أن ترتبط بفاتورة عميل أو مورد واحدة فقط.")
        invoice = self.sales_invoice if self.sales_invoice_id else self.purchase_invoice
        if invoice and invoice.company_id != self.company_id:
            raise ValidationError({"company": "الفاتورة لا تتبع الشركة المحددة."})
        if invoice and invoice.transaction_currency_id is None:
            raise ValidationError("لا يمكن إعادة تقييم فاتورة بالعملة الأساسية.")
        if invoice and self.revaluation_date < invoice.invoice_date:
            raise ValidationError({"revaluation_date": "تاريخ إعادة التقييم لا يجوز أن يسبق تاريخ الفاتورة."})
        if self.rate_date > self.revaluation_date:
            raise ValidationError({"rate_date": "تاريخ سعر الصرف لا يجوز أن يتجاوز تاريخ إعادة التقييم."})
        if self.rate <= 0:
            raise ValidationError({"rate": "سعر الصرف يجب أن يكون أكبر من صفر."})

    def __str__(self):
        invoice_number = self.sales_invoice.invoice_number if self.sales_invoice_id else self.purchase_invoice.invoice_number
        return f"{invoice_number} - {self.revaluation_date}"


class AccountPeriodBalanceBuildState(models.Model):
    """Records whether monthly rollups cover a company's complete posted history."""

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name="account_period_balance_build_state"
    )
    is_complete = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)


class AccountPeriodBalance(models.Model):
    """Atomic monthly account totals used by high-volume financial reports."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="account_period_balances")
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="account_period_balances")
    account = models.ForeignKey(ChartOfAccount, on_delete=models.CASCADE, related_name="period_balances")
    period_start = models.DateField()
    source_type = models.CharField(max_length=16, choices=JournalEntry.Source.choices)
    debit_total = models.DecimalField(max_digits=24, decimal_places=4, default=0)
    credit_total = models.DecimalField(max_digits=24, decimal_places=4, default=0)
    line_count = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("company", "branch", "account", "period_start", "source_type"),
                name="uq_acct_period_balance_scope",
            ),
            models.CheckConstraint(
                condition=Q(debit_total__gte=0) & Q(credit_total__gte=0),
                name="ck_acct_period_balance_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=("company", "period_start", "branch", "account"),
                name="acct_period_balance_lookup_idx",
            ),
        ]
        verbose_name = "رصيد حساب مجمع شهري"
        verbose_name_plural = "الأرصدة الحسابية المجمعة شهريًا"


class AccrualSchedule(models.Model):
    """Approved periodic recognition schedule for prepaid/deferred/accrued balances."""

    class Kind(models.TextChoices):
        PREPAID_EXPENSE = "prepaid_expense", "مصروفات مقدمة"
        DEFERRED_REVENUE = "deferred_revenue", "إيرادات مقدمة"
        ACCRUED_EXPENSE = "accrued_expense", "مصروفات مستحقة"
        ACCRUED_REVENUE = "accrued_revenue", "إيرادات مستحقة"

    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        APPROVED = "approved", "معتمدة"
        COMPLETED = "completed", "مكتملة"
        CANCELLED = "cancelled", "ملغاة"

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="accrual_schedules")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="accrual_schedules")
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="accrual_schedules")
    kind = models.CharField(max_length=24, choices=Kind.choices)
    description = models.CharField(max_length=300)
    start_date = models.DateField()
    end_date = models.DateField()
    total_amount = models.DecimalField(max_digits=20, decimal_places=4)
    debit_account = models.ForeignKey(ChartOfAccount, on_delete=models.PROTECT, related_name="accrual_debit_schedules")
    credit_account = models.ForeignKey(ChartOfAccount, on_delete=models.PROTECT, related_name="accrual_credit_schedules")
    cost_center = models.ForeignKey(CostCenter, null=True, blank=True, on_delete=models.PROTECT, related_name="accrual_schedules")
    source_journal = models.ForeignKey(JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="accrual_schedules")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="created_accrual_schedules")
    approved_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="approved_accrual_schedules")
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-start_date", "-id")
        indexes = [models.Index(fields=("company", "branch", "status", "start_date"), name="accrual_scope_status_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(total_amount__gt=0), name="ck_accrual_amount_positive"),
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="ck_accrual_dates"),
        ]

    def clean(self):
        super().clean()
        if self.branch_id and self.branch.company_id != self.company_id:
            raise ValidationError({"branch": "الفرع يجب أن يتبع نفس الشركة."})
        if self.fiscal_year_id and self.fiscal_year.company_id != self.company_id:
            raise ValidationError({"fiscal_year": "السنة المالية يجب أن تتبع نفس الشركة."})
        if self.fiscal_year_id and not (
            self.fiscal_year.start_date <= self.start_date <= self.fiscal_year.end_date
        ):
            raise ValidationError("السنة المالية المحددة يجب أن تحتوي تاريخ بداية التسوية؛ ويمكن أن تمتد التسوية إلى سنوات مفتوحة تالية.")
        expected = {
            self.Kind.PREPAID_EXPENSE: (ChartOfAccount.Nature.EXPENSE, ChartOfAccount.Nature.ASSET),
            self.Kind.DEFERRED_REVENUE: (ChartOfAccount.Nature.LIABILITY, ChartOfAccount.Nature.REVENUE),
            self.Kind.ACCRUED_EXPENSE: (ChartOfAccount.Nature.EXPENSE, ChartOfAccount.Nature.LIABILITY),
            self.Kind.ACCRUED_REVENUE: (ChartOfAccount.Nature.ASSET, ChartOfAccount.Nature.REVENUE),
        }.get(self.kind)
        if expected and self.debit_account_id and self.credit_account_id:
            if (self.debit_account.nature, self.credit_account.nature) != expected:
                raise ValidationError("طبيعة الحسابات لا تتوافق مع نوع التسوية؛ راجع الحساب المدين والدائن.")
        for field in ("debit_account", "credit_account"):
            account = getattr(self, field, None)
            if account and (
                account.company_id != self.company_id or not account.is_active
                or account.is_group or not account.allow_posting
            ):
                raise ValidationError({field: "اختر حسابًا تفصيليًا نشطًا تابعًا للشركة وقابلًا للترحيل."})
        if self.cost_center_id and (
            self.cost_center.company_id != self.company_id or not self.cost_center.is_active
        ):
            raise ValidationError({"cost_center": "مركز التكلفة يجب أن يكون نشطًا ويتبع نفس الشركة."})
        if self.source_journal_id and (
            self.source_journal.company_id != self.company_id
            or self.source_journal.branch_id != self.branch_id
            or self.source_journal.status != JournalEntry.Status.POSTED
        ):
            raise ValidationError({"source_journal": "القيد المرجعي يجب أن يكون مرحلًا ويتبع نفس الشركة."})
        if self.source_journal_id and self.debit_account_id and self.credit_account_id:
            source_account = (
                self.credit_account
                if self.kind in (self.Kind.PREPAID_EXPENSE, self.Kind.ACCRUED_EXPENSE)
                else self.debit_account
            )
            debit_side_expected = self.kind in (
                self.Kind.PREPAID_EXPENSE,
                self.Kind.ACCRUED_REVENUE,
            )
            source_lines = self.source_journal.lines.filter(account_id=source_account.pk)
            if debit_side_expected:
                source_balance = sum(
                    (line.debit - line.credit for line in source_lines), Decimal("0")
                )
            else:
                source_balance = sum(
                    (line.credit - line.debit for line in source_lines), Decimal("0")
                )
            if source_balance < self.total_amount:
                raise ValidationError({
                    "source_journal": (
                        "القيد المرجعي لا يحتوي على رصيد كافٍ في حساب الميزانية المرتبط "
                        "بنوع التسوية."
                    )
                })


class AccrualInstallment(models.Model):
    """One scheduled recognition amount; journal_entry is the idempotency anchor."""

    schedule = models.ForeignKey(AccrualSchedule, on_delete=models.PROTECT, related_name="installments")
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="accrual_installments")
    period_start = models.DateField()
    period_end = models.DateField()
    amount = models.DecimalField(max_digits=20, decimal_places=4)
    journal_entry = models.OneToOneField(JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="accrual_installment")
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("period_start", "id")
        constraints = [
            models.UniqueConstraint(fields=("schedule", "period_start"), name="uq_accrual_schedule_period"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="ck_accrual_installment_positive"),
            models.CheckConstraint(condition=Q(period_end__gte=models.F("period_start")), name="ck_accrual_installment_dates"),
        ]
