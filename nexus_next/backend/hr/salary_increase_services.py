"""خدمات معاينة واعتماد وتطبيق قرارات الزيادة على الرواتب."""

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Employee, EmployeeSalaryHistory, PayrollCycle,
    SalaryIncreaseDecision, SalaryIncreaseLine,
)
from .services import salary_for_date


def _money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _employees_for_decision(decision, lock=False):
    qs = Employee.objects.filter(
        company_id=decision.company_id,
        status__in=(Employee.Status.ACTIVE, Employee.Status.LEAVE),
    ).exclude(
        employment_status__in=(Employee.EmploymentStatus.RESIGNED, Employee.EmploymentStatus.RETIRED),
    ).filter(
        Q(termination_date__isnull=True) | Q(termination_date__gte=decision.effective_month),
        Q(pension_date__isnull=True) | Q(pension_date__gte=decision.effective_month),
    ).select_related("department", "branch")
    if decision.scope == SalaryIncreaseDecision.Scope.PERMANENT:
        qs = qs.filter(employment_status=Employee.EmploymentStatus.PERMANENT)
    elif decision.scope == SalaryIncreaseDecision.Scope.COMPREHENSIVE_REWARD:
        qs = qs.filter(employment_status=Employee.EmploymentStatus.COMPREHENSIVE_REWARD)
    elif decision.scope == SalaryIncreaseDecision.Scope.TEMPORARY:
        qs = qs.filter(contract_type=Employee.ContractType.TEMPORARY)
    elif decision.scope == SalaryIncreaseDecision.Scope.DEPARTMENT:
        qs = qs.filter(department_id=decision.department_id)
    elif decision.scope == SalaryIncreaseDecision.Scope.SELECTED:
        ids = decision.employee_ids if isinstance(decision.employee_ids, list) else []
        qs = qs.filter(pk__in=ids)
    excluded = decision.excluded_employee_ids if isinstance(decision.excluded_employee_ids, list) else []
    if excluded:
        qs = qs.exclude(pk__in=excluded)
    qs = qs.filter(hire_date__lt=decision.effective_month.replace(day=28) + timedelta(days=4))
    return qs.select_for_update(of=("self",)) if lock else qs


def preview_salary_increase(decision, lock=False):
    if decision.effective_month.day != 1:
        raise ValidationError("شهر التطبيق يجب أن يبدأ من اليوم الأول.")
    if decision.effective_month < date.today().replace(day=1):
        raise ValidationError("لا يمكن تطبيق زيادة بأثر رجعي. اختر الشهر الحالي أو شهرًا قادمًا.")
    employees = _employees_for_decision(decision, lock=lock)
    rows = []
    total = Decimal("0")
    for employee in employees:
        if employee.company_id != decision.company_id:
            raise ValidationError("يوجد موظف من شركة أخرى ضمن القرار.")
        if decision.scope == SalaryIncreaseDecision.Scope.SELECTED and employee.pk not in decision.employee_ids:
            continue
        if EmployeeSalaryHistory.objects.filter(employee=employee, effective_date=decision.effective_month).exists():
            raise ValidationError(f"يوجد تغيير راتب مسجل بالفعل للموظف {employee.full_name_ar} في شهر التطبيق.")
        if EmployeeSalaryHistory.objects.filter(
            employee=employee, effective_date__gt=decision.effective_month,
        ).exists():
            raise ValidationError(
                f"يوجد تغيير راتب بتاريخ لاحق للموظف {employee.full_name_ar}؛ "
                "يجب تطبيق قرارات الزيادة بترتيب زمني حتى لا تتغير قاعدة احتساب زيادة مستقبلية."
            )
        overlapping_decision = SalaryIncreaseLine.objects.filter(
            employee=employee,
            decision__effective_month=decision.effective_month,
            decision__status__in=(
                SalaryIncreaseDecision.Status.APPROVED,
                SalaryIncreaseDecision.Status.APPLIED,
            ),
        ).exclude(decision_id=decision.pk).exists()
        if overlapping_decision:
            raise ValidationError(
                f"يوجد قرار زيادة آخر معتمد أو مطبق للموظف {employee.full_name_ar} في نفس الشهر."
            )
        if SalaryIncreaseLine.objects.filter(
            employee=employee, decision__effective_month=decision.effective_month,
            decision__status=SalaryIncreaseDecision.Status.APPLIED,
        ).exists():
            raise ValidationError(f"سبق تطبيق زيادة للموظف {employee.full_name_ar} في نفس الشهر.")
        month_end = (decision.effective_month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        posted_cycle = PayrollCycle.objects.filter(
            company_id=decision.company_id,
            period_start__lte=month_end,
            period_end__gte=decision.effective_month,
            status__in=(
                PayrollCycle.Status.CALCULATED, PayrollCycle.Status.REVIEW,
                PayrollCycle.Status.APPROVED, PayrollCycle.Status.POSTED,
                PayrollCycle.Status.PAYMENT_PENDING, PayrollCycle.Status.PAID,
            ),
        ).exists()
        if posted_cycle:
            raise ValidationError("توجد دورة مرتبات محتسبة أو تحت المراجعة أو معتمدة أو مرحلة لهذا الشهر؛ أعد مراجعة الدورة قبل تطبيق الزيادة.")
        previous = salary_for_date(employee, decision.effective_month - timedelta(days=1))
        if previous <= 0:
            raise ValidationError(f"الأساسي الحالي للموظف {employee.full_name_ar} غير صالح للزيادة.")
        amount = previous * decision.value / Decimal("100") if decision.method == SalaryIncreaseDecision.Method.PERCENTAGE else decision.value
        amount = _money(amount)
        new_salary = _money(previous + amount)
        rows.append({
            "employee_id": employee.pk, "employee_code": employee.code,
            "employee_name": employee.full_name_ar, "previous_salary": str(previous),
            "increase_amount": str(amount), "new_salary": str(new_salary),
            "department": employee.department.name_ar if employee.department_id else "",
        })
        total += amount
    if not rows:
        raise ValidationError("لا يوجد موظفون مستحقون للزيادة وفق نطاق القرار والاستثناءات المحددة.")
    return {"decision_id": decision.pk, "effective_month": decision.effective_month.isoformat(),
            "employee_count": len(rows), "total_increase_cost": str(_money(total)), "employees": rows}


@transaction.atomic
def approve_salary_increase(decision_id, actor):
    decision = SalaryIncreaseDecision.objects.select_for_update().get(pk=decision_id)
    if decision.status != SalaryIncreaseDecision.Status.DRAFT:
        raise ValidationError("لا يمكن اعتماد القرار إلا إذا كان مسودة.")
    if actor is not None and decision.created_by_id == actor.pk:
        raise PermissionDenied("لا يجوز لمنشئ قرار الزيادة اعتماده؛ يجب أن يعتمده مستخدم مخوّل آخر.")
    preview = preview_salary_increase(decision, lock=True)
    for row in preview["employees"]:
        SalaryIncreaseLine.objects.create(
            decision=decision,
            employee_id=row["employee_id"],
            previous_salary=Decimal(row["previous_salary"]),
            increase_amount=Decimal(row["increase_amount"]),
            new_salary=Decimal(row["new_salary"]),
        )
    decision.status = SalaryIncreaseDecision.Status.APPROVED
    decision.approved_by = actor
    decision.approved_at = timezone.now()
    decision.save(update_fields=("status", "approved_by", "approved_at", "updated_at"))
    return preview


@transaction.atomic
def apply_salary_increase(decision_id, actor):
    decision = SalaryIncreaseDecision.objects.select_for_update().get(pk=decision_id)
    if decision.status != SalaryIncreaseDecision.Status.APPROVED:
        raise ValidationError("يجب اعتماد قرار الزيادة قبل تطبيقه.")
    approved_lines = list(
        SalaryIncreaseLine.objects.select_for_update()
        .filter(decision=decision).select_related("employee").order_by("employee_id")
    )
    if not approved_lines or any(line.salary_history_id for line in approved_lines):
        raise ValidationError("تفاصيل القرار المعتمدة غير موجودة أو سبق تطبيقها.")
    preview = preview_salary_increase(decision, lock=True)
    current_rows = {row["employee_id"]: row for row in preview["employees"]}
    approved_by_id = {line.employee_id: line for line in approved_lines}
    if set(current_rows) != set(approved_by_id):
        raise ValidationError("تغير نطاق الموظفين بعد اعتماد القرار؛ لا يمكن التطبيق قبل إعادة إصدار القرار.")
    for employee_id, row in current_rows.items():
        line = approved_by_id[employee_id]
        if (
            Decimal(row["previous_salary"]) != line.previous_salary
            or Decimal(row["increase_amount"]) != line.increase_amount
            or Decimal(row["new_salary"]) != line.new_salary
        ):
            raise ValidationError("تغير الراتب أو قيمة الزيادة بعد اعتماد القرار؛ لا يمكن التطبيق.")
    employees = [line.employee for line in approved_lines]
    for line in approved_lines:
        employee = line.employee
        history = EmployeeSalaryHistory.objects.create(
            employee=employee, effective_date=decision.effective_month,
            previous_salary=line.previous_salary,
            new_salary=line.new_salary,
            change_type=EmployeeSalaryHistory.ChangeType.ANNUAL_RAISE,
            reason=f"قرار زيادة رقم {decision.number}: {decision.reason}",
            changed_by=actor,
        )
        line.salary_history = history
        line.save(update_fields=("salary_history",))
        if decision.effective_month <= timezone.localdate().replace(day=1):
            # Use this employee's immutable approved line, never a stale
            # preview-loop variable (which could assign the last salary to all).
            employee.basic_salary = line.new_salary
            employee._salary_history_update = True
            try:
                employee.save(update_fields=("basic_salary", "updated_at"))
            finally:
                del employee._salary_history_update
    decision.status = SalaryIncreaseDecision.Status.APPLIED
    decision.applied_by = actor
    decision.applied_at = timezone.now()
    decision.save(update_fields=("status", "applied_by", "applied_at", "updated_at"))
    return {"decision_id": decision.pk, "status": decision.status, "applied_count": len(employees),
            "total_increase_cost": preview["total_increase_cost"]}
