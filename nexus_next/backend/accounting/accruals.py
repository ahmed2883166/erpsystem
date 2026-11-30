"""API for controlled periodic accrual recognition."""
from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from companies.access import accessible_branches, can_access_branch, can_access_company, ensure_fiscal_period_open, has_company_role
from companies.models import Branch, FiscalYear
from audit.models import AuditEvent
from .models import (
    AccrualInstallment, AccrualSchedule, ChartOfAccount, CostCenter,
    JournalEntry, JournalLine,
)
from .services import post_journal


def _month_ranges(start: date, end: date):
    cursor = start
    while cursor <= end:
        last_day = monthrange(cursor.year, cursor.month)[1]
        month_end = min(date(cursor.year, cursor.month, last_day), end)
        yield cursor, month_end
        cursor = month_end.fromordinal(month_end.toordinal() + 1)


class AccrualScheduleView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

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
        ).prefetch_related("installments__journal_entry")
        branch_id = request.query_params.get("branch")
        if branch_id:
            if not str(branch_id).isdigit() or not can_access_branch(request.user, int(branch_id), int(company_id)):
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
        if start < company_year.start_date or end > company_year.end_date:
            raise ValidationError("مدة التسوية يجب أن تقع بالكامل داخل السنة المالية المفتوحة.")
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
            cost_center = CostCenter.objects.filter(pk=int(data["cost_center"]), company_id=company_id, is_active=True).first()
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
        try:
            schedule.full_clean()
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc

        ranges = list(_month_ranges(start, end))
        try:
            for _, period_end in ranges:
                ensure_fiscal_period_open(company_year, period_end, branch_id)
        except DjangoValidationError as exc:
            raise ValidationError(exc.messages) from exc
        places = company_year.company.base_currency.decimal_places
        quantum = Decimal("1").scaleb(-places)
        rounded_total = total.quantize(quantum, rounding=ROUND_HALF_UP)
        regular = (rounded_total / Decimal(len(ranges))).quantize(quantum, rounding=ROUND_HALF_UP)
        if rounded_total <= 0 or regular <= 0:
            raise ValidationError("المبلغ أقل من الحد الذي يسمح بتوزيعه على عدد الفترات المحدد.")
        schedule.total_amount = rounded_total
        with transaction.atomic():
            schedule.save()
            AuditEvent.objects.create(actor=request.user, company=schedule.company, branch=schedule.branch, action=AuditEvent.Action.CREATE, resource="accounting.accrual_schedule.created", object_id=str(schedule.pk), http_method="POST", status_code=201, succeeded=True, metadata={"kind": schedule.kind, "total_amount": str(rounded_total), "installments": len(ranges)})
            remaining = rounded_total
            for index, (period_start, period_end) in enumerate(ranges):
                amount = remaining if index == len(ranges) - 1 else regular
                remaining -= amount
                AccrualInstallment.objects.create(
                    schedule=schedule, period_start=period_start, period_end=period_end, amount=amount,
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
                "id": item.pk, "period_start": item.period_start.isoformat(),
                "period_end": item.period_end.isoformat(), "amount": str(item.amount),
                "journal_entry": item.journal_entry_id,
                "journal_number": item.journal_entry.entry_number if item.journal_entry_id else None,
                "posted_at": item.posted_at.isoformat() if item.posted_at else None,
            } for item in installments],
        }


class AccrualScheduleActionView(APIView):
    permission_classes = (permissions.IsAuthenticated,)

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
            if action == "approve":
                if not has_company_role(request.user, schedule.company_id, ("admin",)):
                    raise PermissionDenied("اعتماد التسويات متاح لمدير الشركة فقط.")
                if schedule.status != AccrualSchedule.Status.DRAFT:
                    raise ValidationError("لا يمكن اعتماد إلا تسوية في حالة مسودة.")
                schedule.status = AccrualSchedule.Status.APPROVED
                schedule.approved_by = request.user
                schedule.approved_at = timezone.now()
                schedule.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
                AuditEvent.objects.create(actor=request.user, company=schedule.company, branch=schedule.branch, action=AuditEvent.Action.ACTION, resource="accounting.accrual_schedule.approved", object_id=str(schedule.pk), http_method="POST", status_code=200, succeeded=True, metadata={"kind": schedule.kind, "total_amount": str(schedule.total_amount)})
                return Response({"detail": "تم اعتماد التسوية."})
            if action != "post":
                raise ValidationError("الإجراء غير معروف.")
            if schedule.status != AccrualSchedule.Status.APPROVED:
                raise ValidationError("يجب اعتماد التسوية قبل الترحيل.")
            if schedule.fiscal_year.status != FiscalYear.Status.OPEN:
                raise ValidationError("السنة المالية مغلقة.")
            installment_id = request.data.get("installment")
            if not str(installment_id or "").isdigit():
                raise ValidationError({"installment": "حدد رقم استحقاق صحيحًا."})
            installment = schedule.installments.select_for_update().filter(pk=int(installment_id)).first()
            if not installment:
                raise ValidationError({"installment": "حدد استحقاقًا تابعًا لهذه التسوية."})
            if installment.journal_entry_id:
                raise ValidationError("تم ترحيل هذا الاستحقاق من قبل؛ لا يمكن تكراره.")
            from companies.access import ensure_fiscal_period_open
            try:
                ensure_fiscal_period_open(schedule.fiscal_year, installment.period_end, schedule.branch_id)
            except DjangoValidationError as exc:
                raise ValidationError(exc.messages) from exc
            entry_number = f"ACR-{schedule.pk}-{installment.period_start:%Y%m}"
            if JournalEntry.objects.filter(
                company=schedule.company, fiscal_year=schedule.fiscal_year, entry_number=entry_number
            ).exists():
                raise ValidationError("رقم قيد التسوية موجود بالفعل؛ أوقف العملية وراجع سجل القيود.")
            entry = JournalEntry.objects.create(
                company=schedule.company, branch=schedule.branch, fiscal_year=schedule.fiscal_year,
                entry_number=entry_number, entry_date=installment.period_end,
                description=f"تسوية دورية: {schedule.description} ({installment.period_start:%Y-%m})",
                source_type=JournalEntry.Source.ACCRUAL, created_by=request.user,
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
                entry = post_journal(entry.pk, actor=request.user)
            except DjangoValidationError as exc:
                detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
                raise ValidationError(detail) from exc
            installment.journal_entry = entry
            installment.posted_at = timezone.now()
            installment.save(update_fields=("journal_entry", "posted_at"))
            AuditEvent.objects.create(actor=request.user, company=schedule.company, branch=schedule.branch, action=AuditEvent.Action.ACTION, resource="accounting.accrual_schedule.installment_posted", object_id=str(installment.pk), http_method="POST", status_code=200, succeeded=True, metadata={"schedule_id": schedule.pk, "journal_entry_id": entry.pk, "amount": str(installment.amount)})
            if not schedule.installments.filter(journal_entry__isnull=True).exists():
                schedule.status = AccrualSchedule.Status.COMPLETED
                schedule.save(update_fields=("status", "updated_at"))
            return Response({"detail": "تم ترحيل الاستحقاق وإنشاء القيد المحاسبي.", "journal_entry": entry.pk})
