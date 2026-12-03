"""API for controlled periodic accrual recognition."""
from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEvent
from companies.access import (
    accessible_branches,
    acquire_fiscal_year_lock,
    can_access_branch,
    can_access_company,
    ensure_fiscal_period_open,
    has_company_role,
)
from companies.models import Branch, FiscalYear
from .permissions import CompanyRolePermission
from .models import (
    AccrualInstallment, AccrualSchedule, ChartOfAccount, CostCenter,
    JournalEntry, JournalLine,
)
from .services import post_journal


def _accrual_segments(start: date, end: date, fiscal_years):
    """Split the schedule by calendar month and fiscal-year boundaries."""
    cursor = start
    while cursor <= end:
        matches = [
            year for year in fiscal_years
            if year.start_date <= cursor <= year.end_date
        ]
        if len(matches) != 1:
            raise ValidationError(
                f"لا توجد سنة مالية مفتوحة واحدة تغطي تاريخ {cursor.isoformat()}؛ راجع تسلسل السنوات المالية."
            )
        fiscal_year = matches[0]
        if fiscal_year.status != FiscalYear.Status.OPEN:
            raise ValidationError(f"السنة المالية {fiscal_year.name} مغلقة ولا يمكن إنشاء استحقاقات داخلها.")
        month_end = date(cursor.year, cursor.month, monthrange(cursor.year, cursor.month)[1])
        segment_end = min(month_end, fiscal_year.end_date, end)
        yield fiscal_year, cursor, segment_end
        cursor = segment_end.fromordinal(segment_end.toordinal() + 1)


class AccrualScheduleView(APIView):
    permission_classes = (CompanyRolePermission,)

    def get(self, request):
        company_id = request.query_params.get("company")
        if not str(company_id or "").isdigit() or not can_access_company(request.user, int(company_id)):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة المحددة.")
        rows = AccrualSchedule.objects.filter(
            company_id=int(company_id),
            branch_id__in=accessible_branches(request.user, int(company_id)).values_list("pk", flat=True),
        ).select_related(
            "branch", "fiscal_year", "debit_account", "credit_account", "cost_center",
            "source_journal", "created_by", "approved_by",
        ).prefetch_related("installments__journal_entry", "installments__fiscal_year")
        branch_id = request.query_params.get("branch")
        if branch_id:
            if not str(branch_id).isdigit() or not can_access_branch(
                request.user, int(branch_id), int(company_id)
            ):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى الفرع المحدد.")
            rows = rows.filter(branch_id=int(branch_id))
        return Response([self._serialize(row) for row in rows])

    def post(self, request):
        data = request.data
        try:
            company_id = int(data.get("company"))
            branch_id = int(data.get("branch"))
            year_id = int(data.get("fiscal_year"))
            debit_id = int(data.get("debit_account"))
            credit_id = int(data.get("credit_account"))
            total = Decimal(str(data.get("total_amount")))
            start = date.fromisoformat(str(data.get("start_date")))
            end = date.fromisoformat(str(data.get("end_date")))
        except (TypeError, ValueError, ArithmeticError):
            raise ValidationError("راجع الشركة والفرع والسنة والحسابات والمبلغ والتواريخ.") from None
        if not can_access_company(request.user, company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الشركة المحددة.")
        if not can_access_branch(request.user, branch_id, company_id):
            raise PermissionDenied("لا تملك صلاحية الوصول إلى الفرع المحدد.")
        if not has_company_role(request.user, company_id, ("admin", "accountant")):
            raise PermissionDenied("إنشاء التسويات متاح لمدير الشركة أو المحاسب.")
        if not total.is_finite() or total <= 0 or end < start:
            raise ValidationError("يجب أن يكون المبلغ موجبًا وتاريخ النهاية لا يسبق البداية.")
        company_year = FiscalYear.objects.filter(pk=year_id, company_id=company_id).first()
        branch = Branch.objects.filter(pk=branch_id, company_id=company_id, is_active=True).first()
        if not company_year or not branch or company_year.status != FiscalYear.Status.OPEN:
            raise ValidationError("الشركة أو الفرع أو السنة المالية غير صالحة أو السنة مغلقة.")
        if not (company_year.start_date <= start <= company_year.end_date):
            raise ValidationError("يجب أن تحتوي السنة المالية المختارة تاريخ بداية التسوية.")
        kind = data.get("kind")
        if kind not in AccrualSchedule.Kind.values:
            raise ValidationError({"kind": "نوع التسوية غير معروف."})
        debit = ChartOfAccount.objects.filter(pk=debit_id, company_id=company_id).first()
        credit = ChartOfAccount.objects.filter(pk=credit_id, company_id=company_id).first()
        if not debit or not credit:
            raise ValidationError("الحساب المدين والدائن يجب أن يتبعا الشركة.")
        cost_center = None
        if data.get("cost_center"):
            if not str(data["cost_center"]).isdigit():
                raise ValidationError({"cost_center": "معرف مركز التكلفة غير صالح."})
            cost_center = CostCenter.objects.filter(
                pk=int(data["cost_center"]), company_id=company_id, is_active=True
            ).first()
            if not cost_center:
                raise ValidationError({"cost_center": "مركز التكلفة غير صالح أو لا يتبع الشركة."})
        source_journal = None
        if data.get("source_journal"):
            if not str(data["source_journal"]).isdigit():
                raise ValidationError({"source_journal": "معرف القيد المرجعي غير صالح."})
            source_journal = JournalEntry.objects.filter(
                pk=int(data["source_journal"]), company_id=company_id, status=JournalEntry.Status.POSTED,
            ).first()
            if not source_journal:
                raise ValidationError({"source_journal": "القيد المرجعي يجب أن يكون مرحلًا ويتبع الشركة."})
        schedule = AccrualSchedule(
            company_id=company_id, branch=branch, fiscal_year=company_year, kind=kind,
            description=str(data.get("description") or "").strip(), start_date=start, end_date=end,
            total_amount=total, debit_account=debit, credit_account=credit,
            cost_center=cost_center, source_journal=source_journal, created_by=request.user,
        )
        if not schedule.description:
            raise ValidationError({"description": "وصف التسوية مطلوب."})
        fiscal_years = list(FiscalYear.objects.filter(
            company_id=company_id, start_date__lte=end, end_date__gte=start,
        ).order_by("start_date"))
        ranges = list(_accrual_segments(start, end, fiscal_years))
        total_days = sum((period_end - period_start).days + 1 for _, period_start, period_end in ranges)
        try:
            for fiscal_year, _, period_end in ranges:
                ensure_fiscal_period_open(fiscal_year, period_end, branch_id)
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc
        places = company_year.company.base_currency.decimal_places
        quantum = Decimal("1").scaleb(-places)
        rounded_total = total.quantize(quantum, rounding=ROUND_HALF_UP)
        if rounded_total <= 0:
            raise ValidationError("المبلغ أقل من الحد النقدي للعملة الأساسية.")
        schedule.total_amount = rounded_total
        with transaction.atomic():
            # Serialize reservations against the same posted source journal. Without
            # this lock, two concurrent schedules could each consume the full balance.
            if schedule.source_journal_id:
                locked_source_journal = JournalEntry.objects.select_for_update().filter(
                    pk=schedule.source_journal_id,
                    company_id=company_id,
                    branch_id=branch_id,
                    status=JournalEntry.Status.POSTED,
                ).first()
                if not locked_source_journal:
                    raise ValidationError({
                        "source_journal": "القيد المرجعي لم يعد مرحلًا أو لا يطابق الشركة والفرع؛ راجع القيد قبل إنشاء التسوية."
                    })
                schedule.source_journal = locked_source_journal
            try:
                schedule.full_clean()
            except DjangoValidationError as exc:
                raise ValidationError(
                    exc.message_dict if hasattr(exc, "message_dict") else exc.messages
                ) from exc
            if schedule.source_journal_id:
                source_is_credit_account = kind in (
                    AccrualSchedule.Kind.PREPAID_EXPENSE,
                    AccrualSchedule.Kind.ACCRUED_EXPENSE,
                )
                source_account = schedule.credit_account if source_is_credit_account else schedule.debit_account
                source_lines = schedule.source_journal.lines.filter(account_id=source_account.pk)
                source_is_debit_balance = kind in (
                    AccrualSchedule.Kind.PREPAID_EXPENSE,
                    AccrualSchedule.Kind.ACCRUED_REVENUE,
                )
                if source_is_debit_balance:
                    source_balance = sum(
                        (line.debit - line.credit for line in source_lines), Decimal("0")
                    )
                else:
                    source_balance = sum(
                        (line.credit - line.debit for line in source_lines), Decimal("0")
                    )
                account_field = "credit_account_id" if source_is_credit_account else "debit_account_id"
                reserved = sum(
                    AccrualSchedule.objects.filter(
                        source_journal_id=schedule.source_journal_id,
                        kind=kind,
                        status__in=(
                            AccrualSchedule.Status.DRAFT,
                            AccrualSchedule.Status.APPROVED,
                            AccrualSchedule.Status.COMPLETED,
                        ),
                        **{account_field: source_account.pk},
                    ).values_list("total_amount", flat=True),
                    Decimal("0"),
                )
                if reserved + rounded_total > source_balance:
                    raise ValidationError({
                        "source_journal": (
                            "الرصيد المتاح في القيد المرجعي لا يكفي بعد احتساب التسويات "
                            "الأخرى المرتبطة به؛ لا يمكن حجز نفس الرصيد أكثر من مرة."
                        )
                    })
            schedule.save()
            AuditEvent.objects.create(
                actor=request.user,
                company=schedule.company,
                branch=schedule.branch,
                action=AuditEvent.Action.CREATE,
                resource="accounting.accrual_schedule.created",
                object_id=str(schedule.pk),
                http_method="POST",
                status_code=201,
                succeeded=True,
                metadata={
                    "kind": schedule.kind,
                    "total_amount": str(rounded_total),
                    "installments": len(ranges),
                    "allocation": "daily_prorata",
                },
            )
            remaining = rounded_total
            for index, (period_year, period_start, period_end) in enumerate(ranges):
                if index == len(ranges) - 1:
                    amount = remaining
                else:
                    days = Decimal((period_end - period_start).days + 1)
                    amount = (rounded_total * days / Decimal(total_days)).quantize(
                        quantum, rounding=ROUND_HALF_UP
                    )
                    remaining -= amount
                if amount <= 0:
                    raise ValidationError(
                        "المبلغ لا يكفي لتكوين استحقاق موجب لكل فترة؛ زِد المبلغ أو قصّر المدة."
                    )
                AccrualInstallment.objects.create(
                    schedule=schedule, fiscal_year=period_year,
                    period_start=period_start, period_end=period_end, amount=amount,
                )
        return Response(self._serialize(schedule), status=status.HTTP_201_CREATED)

    @staticmethod
    def _serialize(row):
        installments = list(row.installments.all())
        return {
            "id": row.pk, "company": row.company_id, "branch": row.branch_id,
            "branch_name": row.branch.name_ar, "fiscal_year": row.fiscal_year_id,
            "kind": row.kind, "description": row.description, "start_date": row.start_date.isoformat(),
            "end_date": row.end_date.isoformat(), "total_amount": str(row.total_amount),
            "debit_account": row.debit_account_id, "debit_account_code": row.debit_account.code,
            "debit_account_name": row.debit_account.name_ar,
            "credit_account": row.credit_account_id, "credit_account_code": row.credit_account.code,
            "credit_account_name": row.credit_account.name_ar, "cost_center": row.cost_center_id,
            "source_journal": row.source_journal_id, "status": row.status,
            "created_by": row.created_by_id, "approved_by": row.approved_by_id,
            "approved_at": row.approved_at.isoformat() if row.approved_at else None,
            "installments": [{
                "id": item.pk, "fiscal_year": item.fiscal_year_id,
                "fiscal_year_name": item.fiscal_year.name,
                "period_start": item.period_start.isoformat(),
                "period_end": item.period_end.isoformat(), "amount": str(item.amount),
                "journal_entry": item.journal_entry_id,
                "journal_number": item.journal_entry.entry_number if item.journal_entry_id else None,
                "posted_at": item.posted_at.isoformat() if item.posted_at else None,
            } for item in installments],
        }


def post_accrual_installment(schedule, installment, actor=None):
    """Create and post one due installment; caller must hold schedule/installment row locks."""
    if schedule.status != AccrualSchedule.Status.APPROVED:
        raise ValidationError("يجب اعتماد التسوية قبل الترحيل.")
    if schedule.source_journal_id:
        source_journal = JournalEntry.objects.select_for_update().get(
            pk=schedule.source_journal_id
        )
        if source_journal.status != JournalEntry.Status.POSTED:
            raise ValidationError("تم عكس القيد المرجعي أو لم يعد مرحلًا؛ أوقفنا الاستحقاق لحماية الرصيد المحاسبي.")
    if not schedule.branch.is_active:
        raise ValidationError("الفرع موقوف؛ لا يمكن ترحيل استحقاقاته قبل إعادة تفعيله.")
    if installment.journal_entry_id:
        raise ValidationError("تم ترحيل هذا الاستحقاق من قبل؛ لا يمكن تكراره.")
    if installment.period_end > timezone.localdate():
        raise ValidationError("لا يمكن ترحيل الاستحقاق قبل نهاية فترته؛ انتظر تاريخ الاستحقاق أو استخدم الترحيل المجدول.")
    if installment.fiscal_year.status != FiscalYear.Status.OPEN:
        raise ValidationError("السنة المالية الخاصة بهذا الاستحقاق مغلقة.")
    try:
        ensure_fiscal_period_open(installment.fiscal_year, installment.period_end, schedule.branch_id)
    except DjangoValidationError as exc:
        raise ValidationError(exc.messages) from exc
    entry_number = f"ACR-{schedule.pk}-{installment.fiscal_year_id}-{installment.period_start:%Y%m}"
    if JournalEntry.objects.filter(
        company=schedule.company, fiscal_year=installment.fiscal_year, entry_number=entry_number
    ).exists():
        raise ValidationError("رقم قيد التسوية موجود بالفعل؛ أوقف العملية وراجع سجل القيود.")
    entry = JournalEntry.objects.create(
        company=schedule.company, branch=schedule.branch, fiscal_year=installment.fiscal_year,
        entry_number=entry_number, entry_date=installment.period_end,
        description=f"تسوية دورية: {schedule.description} ({installment.period_start:%Y-%m})",
        source_type=JournalEntry.Source.ACCRUAL, created_by=actor,
    )
    JournalLine.objects.create(
        entry=entry, account=schedule.debit_account, debit=installment.amount, credit=0,
        description=schedule.description, cost_center=schedule.cost_center,
    )
    JournalLine.objects.create(
        entry=entry, account=schedule.credit_account, debit=0, credit=installment.amount,
        description=schedule.description, cost_center=schedule.cost_center,
    )
    try:
        entry = post_journal(entry.pk, actor=actor)
    except DjangoValidationError as exc:
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        raise ValidationError(detail) from exc
    installment.journal_entry = entry
    installment.posted_at = timezone.now()
    installment.save(update_fields=("journal_entry", "posted_at"))
    AuditEvent.objects.create(
        actor=actor, company=schedule.company, branch=schedule.branch,
        action=AuditEvent.Action.ACTION, resource="accounting.accrual_schedule.installment_posted",
        object_id=str(installment.pk), http_method="POST", status_code=200, succeeded=True,
        metadata={
            "schedule_id": schedule.pk,
            "journal_entry_id": entry.pk,
            "amount": str(installment.amount),
        },
    )
    if not schedule.installments.filter(journal_entry__isnull=True).exists():
        schedule.status = AccrualSchedule.Status.COMPLETED
        schedule.save(update_fields=("status", "updated_at"))
    return entry


class AccrualScheduleActionView(APIView):
    permission_classes = (CompanyRolePermission,)

    def post(self, request, schedule_id, action):
        with transaction.atomic():
            schedule = get_object_or_404(AccrualSchedule.objects.select_for_update().select_related(
                "company", "branch", "fiscal_year", "company__base_currency",
                "debit_account", "credit_account",
            ), pk=schedule_id)
            if not can_access_company(request.user, schedule.company_id) or not can_access_branch(
                request.user, schedule.branch_id, schedule.company_id
            ):
                raise PermissionDenied("لا تملك صلاحية الوصول إلى التسوية.")
            if not has_company_role(request.user, schedule.company_id, ("admin", "accountant")):
                raise PermissionDenied("لا تملك صلاحية تنفيذ هذا الإجراء.")
            if action == "cancel":
                if not has_company_role(request.user, schedule.company_id, ("admin",)):
                    raise PermissionDenied("إلغاء التسويات متاح لمدير الشركة فقط.")
                if schedule.status not in (
                    AccrualSchedule.Status.DRAFT,
                    AccrualSchedule.Status.APPROVED,
                ):
                    raise ValidationError("لا يمكن إلغاء تسوية مكتملة أو ملغاة.")
                if schedule.installments.filter(journal_entry__isnull=False).exists():
                    raise ValidationError(
                        "لا يمكن إلغاء تسوية لها استحقاقات مرحلة؛ يجب عكس قيود الاستحقاقات أولًا."
                    )
                previous_status = schedule.status
                schedule.status = AccrualSchedule.Status.CANCELLED
                schedule.save(update_fields=("status", "updated_at"))
                AuditEvent.objects.create(
                    actor=request.user,
                    company=schedule.company,
                    branch=schedule.branch,
                    action=AuditEvent.Action.ACTION,
                    resource="accounting.accrual_schedule.cancelled",
                    object_id=str(schedule.pk),
                    http_method="POST",
                    status_code=200,
                    succeeded=True,
                    metadata={"previous_status": previous_status, "reason": str(request.data.get("reason", ""))[:500]},
                )
                return Response({"detail": "تم إلغاء التسوية."})
            if action == "approve":
                if not has_company_role(request.user, schedule.company_id, ("admin",)):
                    raise PermissionDenied("اعتماد التسويات متاح لمدير الشركة فقط.")
                if schedule.status != AccrualSchedule.Status.DRAFT:
                    raise ValidationError("لا يمكن اعتماد إلا تسوية في حالة مسودة.")
                if not schedule.branch.is_active:
                    raise ValidationError("الفرع موقوف؛ لا يمكن اعتماد تسوياته.")
                try:
                    installments = list(
                        schedule.installments.select_related("fiscal_year").order_by("period_start", "pk")
                    )
                    if not installments:
                        raise ValidationError("لا توجد استحقاقات مجدولة لاعتمادها.")
                    # Share the same advisory locks used by fiscal-year/period closure.
                    # This prevents approval racing with closure after the close review.
                    fiscal_years = {}
                    for year_id in sorted({item.fiscal_year_id for item in installments}):
                        year = FiscalYear.objects.get(pk=year_id)
                        acquire_fiscal_year_lock(year, shared=True)
                        year.refresh_from_db(fields=("status",))
                        if year.status != FiscalYear.Status.OPEN:
                            raise ValidationError(
                                f"السنة المالية {year.name} مغلقة؛ لا يمكن اعتماد التسوية."
                            )
                        fiscal_years[year_id] = year
                    schedule.full_clean()
                    for installment in installments:
                        ensure_fiscal_period_open(
                            fiscal_years[installment.fiscal_year_id],
                            installment.period_end, schedule.branch_id,
                        )
                except DjangoValidationError as exc:
                    raise ValidationError(
                        exc.message_dict if hasattr(exc, "message_dict") else exc.messages
                    ) from exc
                schedule.status = AccrualSchedule.Status.APPROVED
                schedule.approved_by = request.user
                schedule.approved_at = timezone.now()
                schedule.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
                AuditEvent.objects.create(
                    actor=request.user,
                    company=schedule.company,
                    branch=schedule.branch,
                    action=AuditEvent.Action.ACTION,
                    resource="accounting.accrual_schedule.approved",
                    object_id=str(schedule.pk),
                    http_method="POST",
                    status_code=200,
                    succeeded=True,
                    metadata={
                        "kind": schedule.kind,
                        "total_amount": str(schedule.total_amount),
                    },
                )
                return Response({"detail": "تم اعتماد التسوية."})
            if action != "post":
                raise ValidationError("الإجراء غير معروف.")
            if schedule.status != AccrualSchedule.Status.APPROVED:
                raise ValidationError("يجب اعتماد التسوية قبل الترحيل.")
            installment_id = request.data.get("installment")
            if not str(installment_id or "").isdigit():
                raise ValidationError({"installment": "حدد رقم استحقاق صحيحًا."})
            installment = (
                schedule.installments.select_for_update()
                .select_related("fiscal_year")
                .filter(pk=int(installment_id))
                .first()
            )
            if not installment:
                raise ValidationError({"installment": "حدد استحقاقًا تابعًا لهذه التسوية."})
            entry = post_accrual_installment(schedule, installment, actor=request.user)
            return Response(
                {"detail": "تم ترحيل الاستحقاق وإنشاء القيد المحاسبي.", "journal_entry": entry.pk}
            )
