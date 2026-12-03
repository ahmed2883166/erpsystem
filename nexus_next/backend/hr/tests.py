from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.contrib.auth.models import Permission
from rest_framework.test import APIClient

from accounts.models import User
from companies.models import Branch, Company, CompanyMembership, Currency, ExchangeRate, FiscalYear
from accounting.models import AccountRole, ChartOfAccount, JournalEntry, JournalLine
from treasury.models import TreasuryAccount, TreasuryTransaction
from hr.services import post_payroll_cycle, complete_payroll_payment, cancel_payroll_payment_preparation, prepare_payroll_payment

from hr.models import Department, Employee, EmployeeBonusRun, EmployeeBonusLine, EmployeeBusinessTrip, EmployeeDisciplinaryAction, EmployeeSalaryHistory, EmployeeEmploymentEvent, EndOfServiceRuleSet, EndOfServiceSettlement, PayrollCycle, PayrollResult, PayrollResultLine, PayrollComponent, PayrollPosting, LeaveRequest, EmployeeLeaveBalance, AttendanceRecord, EmployeeLoan, LoanInstallment, PayrollRuleSet, EmployeeComponent
from hr.services import calculate_component, calculate_payroll_cycle, money, salary_for_date

# Egypt salary-tax tables under Law 7/2024, effective for salaries from 2024-03-01.
# The income ceiling selects the applicable column; lower brackets disappear as income rises.
EGYPT_2026_TAX_BRACKET_GROUPS = [
    {"income_max": "600000", "brackets": [
        {"up_to": "40000", "rate": "0"}, {"up_to": "55000", "rate": "10"},
        {"up_to": "70000", "rate": "15"}, {"up_to": "200000", "rate": "20"},
        {"up_to": "400000", "rate": "22.5"}, {"up_to": None, "rate": "25"},
    ]},
    {"income_max": "700000", "brackets": [
        {"up_to": "55000", "rate": "10"}, {"up_to": "70000", "rate": "15"},
        {"up_to": "200000", "rate": "20"}, {"up_to": "400000", "rate": "22.5"},
        {"up_to": None, "rate": "25"},
    ]},
    {"income_max": "800000", "brackets": [
        {"up_to": "70000", "rate": "15"}, {"up_to": "200000", "rate": "20"},
        {"up_to": "400000", "rate": "22.5"}, {"up_to": None, "rate": "25"},
    ]},
    {"income_max": "900000", "brackets": [
        {"up_to": "200000", "rate": "20"}, {"up_to": "400000", "rate": "22.5"},
        {"up_to": None, "rate": "25"},
    ]},
    {"income_max": "1200000", "brackets": [
        {"up_to": "400000", "rate": "22.5"}, {"up_to": None, "rate": "25"},
    ]},
    {"income_max": None, "brackets": [
        {"up_to": "1200000", "rate": "25"}, {"up_to": None, "rate": "27.5"},
    ]},
]


from hr.serializers import EmployeeSerializer, LeaveRequestSerializer




class EmployeeSalaryHistoryGuardTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        self.company = Company.objects.create(
            code="HR-SALARY-GUARD", name_ar="شركة اختبار حماية الراتب",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.department = Department.objects.create(
            company=self.company, code="ACC", name_ar="الحسابات",
        )
        self.employee = Employee.objects.create(
            company=self.company, code="EMP-001", full_name_ar="موظف اختبار",
            branch=self.branch, department=self.department,
            hire_date=date(2026, 1, 1), basic_salary=Decimal("10000"),
            currency=self.currency,
        )

    def test_employee_salary_currency_defaults_to_company_base_currency(self):
        sar = Currency.objects.get_or_create(code="SAR", defaults={"name_ar": "ريال سعودي"})[0]
        company = Company.objects.create(
            code="HR-SAR-DEFAULT", name_ar="شركة سعودية",
            country="SA", activity="commercial", base_currency=sar,
        )
        branch = Branch.objects.create(
            company=company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        employee = Employee.objects.create(
            company=company, code="SAR-EMP", full_name_ar="موظف سعودي",
            branch=branch, hire_date=date(2026, 1, 1), basic_salary=Decimal("8000"),
        )
        self.assertEqual(employee.currency_id, sar.pk)

    def test_employee_api_rejects_salary_currency_different_from_company_base(self):
        sar = Currency.objects.get_or_create(code="SAR", defaults={"name_ar": "ريال سعودي"})[0]
        serializer = EmployeeSerializer(data={
            "company": self.company.pk,
            "code": "EMP-WRONG-CURRENCY",
            "full_name_ar": "موظف بعملة خاطئة",
            "branch": self.branch.pk,
            "hire_date": "2026-01-01",
            "basic_salary": "5000",
            "currency": sar.pk,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("currency", serializer.errors)

    def test_department_can_be_edited_without_employee_salary_field_error(self):
        self.department.name_ar = "الإدارة المالية"
        self.department.save(update_fields=("name_ar",))
        self.department.refresh_from_db()
        self.assertEqual(self.department.name_ar, "الإدارة المالية")

    def test_employee_salary_cannot_be_changed_outside_salary_history(self):
        self.employee.basic_salary = Decimal("12000")
        with self.assertRaises(ValidationError):
            self.employee.save(update_fields=("basic_salary", "updated_at"))

    def test_salary_history_workflow_can_apply_authorized_salary_change(self):
        self.employee.basic_salary = Decimal("12000")
        self.employee._salary_history_update = True
        try:
            self.employee.save(update_fields=("basic_salary", "updated_at"))
        finally:
            del self.employee._salary_history_update
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.basic_salary, Decimal("12000.0000"))


    def test_employee_transfer_without_effective_date_uses_local_date(self):
        destination = Branch.objects.create(
            company=self.company, code="SECOND", name_ar="الفرع الثاني",
        )
        serializer = EmployeeSerializer(
            instance=self.employee,
            data={"branch": destination.pk, "change_reason": "نقل إلى الفرع الثاني"},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        updated = serializer.save()
        self.assertEqual(updated.branch_id, destination.pk)
        event = EmployeeEmploymentEvent.objects.get(
            employee=updated,
            event_type=EmployeeEmploymentEvent.EventType.TRANSFER,
        )
        self.assertEqual(event.effective_date, timezone.localdate())

    def test_end_of_service_settlement_clean_validates_decimal_snapshots(self):
        rule_set = EndOfServiceRuleSet.objects.create(
            company=self.company, name="قاعدة 2026",
            effective_from=date(2026, 1, 1),
            monthly_multiplier=Decimal("1"),
            max_service_months=20,
        )
        settlement = EndOfServiceSettlement(
            employee=self.employee,
            rule_set=rule_set,
            service_start_date=date(2026, 1, 1),
            service_end_date=date(2026, 12, 31),
            service_months=12,
            eligible_months=12,
            basic_salary_snapshot=Decimal("10000.0000"),
            monthly_multiplier_snapshot=Decimal("1.0000"),
            max_service_months_snapshot=20,
            base_entitlement=Decimal("120000.0000"),
            leave_balance_days_snapshot=Decimal("0"),
            leave_daily_divisor_snapshot=Decimal("30"),
            leave_cash_snapshot=Decimal("0"),
            outstanding_loans_snapshot=Decimal("0"),
            additional_entitlements=Decimal("0"),
            deductions=Decimal("0"),
            net_amount=Decimal("120000.0000"),
            currency=self.currency,
            reason="اختبار تحقق نهاية الخدمة",
        )
        settlement.full_clean()


class PayrollTaxPipelineTests(TestCase):
    def test_unpaid_leave_pays_only_components_explicitly_allowed_to_continue(self):
        currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        company = Company.objects.create(
            code="HR-UNPAID-ALLOW", name_ar="شركة اختبار بدل الإجازة بدون راتب",
            country="EG", activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        employee = Employee.objects.create(
            company=company, code="EMP-UNPAID", full_name_ar="موظف إجازة بدون راتب",
            branch=branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("10000"), currency=currency,
            employment_status=Employee.EmploymentStatus.UNPAID_LEAVE,
        )
        cycle = PayrollCycle.objects.create(
            company=company, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1),
        )
        regular_allowance = PayrollComponent.objects.create(
            company=company, code="REG-ALLOW", name_ar="بدل لا يصرف أثناء الإجازة",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
        )
        continuing_allowance = PayrollComponent.objects.create(
            company=company, code="CONT-ALLOW", name_ar="بدل يستمر أثناء الإجازة",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            pay_during_unpaid_leave=True,
        )
        EmployeeComponent.objects.create(
            employee=employee, component=regular_allowance,
            value=Decimal("700"), effective_from=date(2026, 1, 1),
        )
        EmployeeComponent.objects.create(
            employee=employee, component=continuing_allowance,
            value=Decimal("500"), effective_from=date(2026, 1, 1),
        )

        calculate_payroll_cycle(cycle.pk)

        result = cycle.results.get(employee=employee)
        self.assertEqual(result.earnings_total, Decimal("500.00"))
        self.assertEqual(result.net_pay, Decimal("500.00"))
        self.assertEqual(result.lines.get(code_snapshot="BASIC").amount, Decimal("0.00"))
        self.assertFalse(result.lines.filter(code_snapshot="REG-ALLOW").exists())
        self.assertEqual(result.lines.get(code_snapshot="CONT-ALLOW").amount, Decimal("500.00"))

    def test_employee_insurance_is_subtracted_before_progressive_tax_even_if_tax_assignment_is_older(self):
        currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        company = Company.objects.create(
            code="HR-TAX-PIPE", name_ar="شركة اختبار وعاء الضريبة",
            country="EG", activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        employee = Employee.objects.create(
            company=company, code="EMP-TAX", full_name_ar="موظف ضريبة",
            branch=branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("50000"), currency=currency,
            is_insured=True, insurance_wage=Decimal("10000"),
        )
        rule_set = PayrollRuleSet.objects.create(
            company=company, country="EG", name="قواعد مصر 2026",
            effective_from=date(2026, 1, 1),
            configuration={
                "insurance": {
                    "min_base": "2700", "max_base": "16700",
                    "employee_rate": "11", "employer_rate": "18.75",
                },
                "tax": {
                    "annual_personal_exemption": "20000",
                    "annual_bracket_groups": EGYPT_2026_TAX_BRACKET_GROUPS,
                },
            },
        )
        cycle = PayrollCycle.objects.create(
            company=company, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1),
            rule_set=rule_set,
        )
        insurance = PayrollComponent.objects.create(
            company=company, code="INS", name_ar="تأمينات الموظف",
            kind=PayrollComponent.Kind.DEDUCTION,
            method=PayrollComponent.Method.EMPLOYEE_INSURANCE,
        )
        employer_insurance = PayrollComponent.objects.create(
            company=company, code="ER-INS", name_ar="حصة صاحب العمل",
            kind=PayrollComponent.Kind.EMPLOYER_SHARE,
            method=PayrollComponent.Method.EMPLOYER_INSURANCE,
        )
        tax = PayrollComponent.objects.create(
            company=company, code="TAX", name_ar="ضريبة المرتبات",
            kind=PayrollComponent.Kind.DEDUCTION,
            method=PayrollComponent.Method.PROGRESSIVE_TAX,
        )
        # Deliberately make the tax assignment sort before insurance.
        EmployeeComponent.objects.create(
            employee=employee, component=tax, effective_from=date(2026, 1, 2),
        )
        EmployeeComponent.objects.create(
            employee=employee, component=insurance, effective_from=date(2026, 1, 1),
        )
        EmployeeComponent.objects.create(
            employee=employee, component=employer_insurance, effective_from=date(2026, 1, 1),
        )
        uninsured = Employee.objects.create(
            company=company, code="EMP-NO-INS", full_name_ar="موظف غير خاضع",
            branch=branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("50000"), currency=currency, is_insured=False,
        )
        EmployeeComponent.objects.create(
            employee=uninsured, component=insurance, effective_from=date(2026, 1, 1),
        )
        EmployeeComponent.objects.create(
            employee=uninsured, component=employer_insurance, effective_from=date(2026, 1, 1),
        )

        calculate_payroll_cycle(cycle.pk)

        result = cycle.results.get(employee=employee)
        insurance_line = result.lines.get(code_snapshot="INS")
        tax_line = result.lines.get(code_snapshot="TAX")
        employer_line = result.lines.get(code_snapshot="ER-INS")
        self.assertEqual(insurance_line.amount, Decimal("1100.00"))
        self.assertEqual(insurance_line.calculation_snapshot["insurance_base"], "10000.0000")
        self.assertEqual(employer_line.amount, Decimal("1875.00"))
        self.assertEqual(employer_line.calculation_snapshot["insurance_base"], "10000.0000")
        uninsured_result = cycle.results.get(employee=uninsured)
        self.assertFalse(uninsured_result.lines.filter(code_snapshot__in=("INS", "ER-INS")).exists())
        self.assertEqual(tax_line.calculation_snapshot["taxable_base"], "48900.00")
        self.assertEqual(tax_line.calculation_snapshot["taxable_base_before_employee_insurance"], "50000.00")


    def test_payroll_calculation_includes_active_employee_loan_installment(self):
        currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        company = Company.objects.create(
            code="HR-LOAN-CALC", name_ar="شركة اختبار قسط السلفة",
            country="EG", activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        employee = Employee.objects.create(
            company=company, code="EMP-LOAN", full_name_ar="موظف عليه سلفة",
            branch=branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("10000"), currency=currency,
        )
        cycle = PayrollCycle.objects.create(
            company=company, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1),
        )
        loan = EmployeeLoan.objects.create(
            employee=employee, reference="LOAN-CALC-001",
            issue_date=date(2025, 12, 1), principal=Decimal("2000"),
            installment_count=2, installment_amount=Decimal("1000"),
            outstanding_balance=Decimal("2000"), status=EmployeeLoan.Status.ACTIVE,
        )
        LoanInstallment.objects.create(
            loan=loan, due_date=date(2026, 1, 15),
            amount=Decimal("1000"), status=LoanInstallment.Status.DUE,
        )

        calculate_payroll_cycle(cycle.pk)

        result = cycle.results.get(employee=employee)
        self.assertEqual(result.employee_deductions_total, Decimal("1000.00"))
        self.assertEqual(result.net_pay, Decimal("9000.00"))
        self.assertTrue(result.lines.filter(code_snapshot__startswith="LOAN-").exists())


    def test_payroll_includes_only_approved_disciplinary_deductions_effective_in_period(self):
        currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        company = Company.objects.create(
            code="HR-DISC-PAY", name_ar="شركة اختبار خصم الجزاءات",
            country="EG", activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        employee = Employee.objects.create(
            company=company, code="EMP-DISC", full_name_ar="موظف جزاءات",
            branch=branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("10000"), currency=currency,
        )
        cycle = PayrollCycle.objects.create(
            company=company, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1),
        )
        approved = EmployeeDisciplinaryAction.objects.create(
            employee=employee, kind=EmployeeDisciplinaryAction.Kind.DEDUCTION,
            incident_date=date(2026, 1, 8), effective_from=date(2026, 1, 12),
            deduction_amount=Decimal("500"), reason="جزاء معتمد",
            status=EmployeeDisciplinaryAction.Status.APPROVED,
        )
        EmployeeDisciplinaryAction.objects.create(
            employee=employee, kind=EmployeeDisciplinaryAction.Kind.DEDUCTION,
            incident_date=date(2026, 1, 9), effective_from=date(2026, 1, 15),
            deduction_amount=Decimal("250"), reason="جزاء لم يعتمد",
            status=EmployeeDisciplinaryAction.Status.PENDING,
        )
        EmployeeDisciplinaryAction.objects.create(
            employee=employee, kind=EmployeeDisciplinaryAction.Kind.DEDUCTION,
            incident_date=date(2026, 2, 2), effective_from=date(2026, 2, 2),
            deduction_amount=Decimal("300"), reason="جزاء لفترة لاحقة",
            status=EmployeeDisciplinaryAction.Status.APPROVED,
        )

        calculate_payroll_cycle(cycle.pk)

        result = cycle.results.get(employee=employee)
        self.assertEqual(result.employee_deductions_total, Decimal("500.00"))
        self.assertEqual(result.net_pay, Decimal("9500.00"))
        line = result.lines.get(code_snapshot="DISCIPLINE-" + str(approved.pk))
        self.assertEqual(line.amount, Decimal("500.00"))
        self.assertEqual(line.calculation_snapshot["disciplinary_action_id"], approved.pk)



class PayrollCalculationTests(SimpleTestCase):
    def test_monthly_daily_divisor_rounds_money(self):
        self.assertEqual(money(Decimal("12000") * Decimal("15") / Decimal("30")), Decimal("6000.00"))

    def test_float_money_input_is_converted_through_its_decimal_string(self):
        self.assertEqual(money(0.1), Decimal("0.10"))

    def test_fixed_and_percent_components(self):
        fixed = PayrollComponent(method=PayrollComponent.Method.FIXED, default_value=Decimal("750"))
        percent = PayrollComponent(method=PayrollComponent.Method.PERCENT_BASIC, default_value=Decimal("10"))
        self.assertEqual(calculate_component(fixed, Decimal("750"), Decimal("12000"), Decimal("30"), Decimal("0"), Decimal("30"), Decimal("0")), Decimal("750.00"))
        self.assertEqual(calculate_component(percent, Decimal("10"), Decimal("12000"), Decimal("30"), Decimal("0"), Decimal("30"), Decimal("0")), Decimal("1200.00"))

    def test_friday_double_day_uses_two_daily_rates(self):
        friday = PayrollComponent(method="friday_double_day", default_value=Decimal("0"))
        self.assertEqual(calculate_component(friday, None, Decimal("12000"), Decimal("30"), Decimal("0"), Decimal("30"), Decimal("2")), Decimal("1600.00"))

    def test_employee_insurance_uses_configured_capped_base(self):
        component = PayrollComponent(method=PayrollComponent.Method.EMPLOYEE_INSURANCE)
        config = {"insurance": {"min_base": 2000, "max_base": 6000, "employee_rate": 10, "employer_rate": 15}}
        amount = calculate_component(component, None, Decimal("8000"), Decimal("30"), Decimal("0"), Decimal("30"), Decimal("0"), config, Decimal("8000"), Decimal("8000"))
        self.assertEqual(amount, Decimal("600.00"))

    def test_egypt_2026_tax_base_is_reduced_by_employee_insurance(self):
        insurance_component = PayrollComponent(method=PayrollComponent.Method.EMPLOYEE_INSURANCE)
        tax_component = PayrollComponent(method=PayrollComponent.Method.PROGRESSIVE_TAX)
        config = {
            "insurance": {
                "min_base": "2700", "max_base": "16700",
                "employee_rate": "11", "employer_rate": "18.75",
            },
            "tax": {
                "annual_personal_exemption": "20000",
                "annual_bracket_groups": EGYPT_2026_TAX_BRACKET_GROUPS,
            },
        }
        gross_monthly_base = Decimal("50000")
        employee_insurance = calculate_component(
            insurance_component, None, gross_monthly_base, Decimal("30"),
            Decimal("0"), Decimal("30"), Decimal("0"), config,
            gross_monthly_base, gross_monthly_base,
        )
        self.assertEqual(employee_insurance, Decimal("1837.00"))
        taxable_after_insurance = gross_monthly_base - employee_insurance
        tax_after_insurance = calculate_component(
            tax_component, None, gross_monthly_base, Decimal("30"),
            Decimal("0"), Decimal("30"), Decimal("0"), config,
            taxable_after_insurance, gross_monthly_base,
        )
        tax_without_deduction = calculate_component(
            tax_component, None, gross_monthly_base, Decimal("30"),
            Decimal("0"), Decimal("30"), Decimal("0"), config,
            gross_monthly_base, gross_monthly_base,
        )
        self.assertLess(tax_after_insurance, tax_without_deduction)

    def test_egypt_2026_tax_selects_the_high_income_statutory_column(self):
        component = PayrollComponent(method=PayrollComponent.Method.PROGRESSIVE_TAX)
        config = {"tax": {
            "annual_personal_exemption": "20000",
            "annual_bracket_groups": EGYPT_2026_TAX_BRACKET_GROUPS,
        }}
        amount = calculate_component(
            component, None, Decimal("2000000") / Decimal("12"), Decimal("30"),
            Decimal("0"), Decimal("30"), Decimal("0"), config,
            Decimal("2000000") / Decimal("12"), Decimal("2000000") / Decimal("12"),
        )
        self.assertEqual(amount, Decimal("42875.00"))

    def test_egypt_2026_tax_uses_the_zero_and_lower_brackets_below_600k(self):
        component = PayrollComponent(method=PayrollComponent.Method.PROGRESSIVE_TAX)
        config = {"tax": {
            "annual_personal_exemption": "20000",
            "annual_bracket_groups": EGYPT_2026_TAX_BRACKET_GROUPS,
        }}
        amount = calculate_component(
            component, None, Decimal("50000"), Decimal("30"), Decimal("0"),
            Decimal("30"), Decimal("0"), config, Decimal("50000"), Decimal("50000"),
        )
        self.assertEqual(amount, Decimal("9979.17"))

    def test_progressive_tax_uses_configured_annual_brackets(self):
        component = PayrollComponent(method=PayrollComponent.Method.PROGRESSIVE_TAX)
        config = {"tax": {"annual_personal_exemption": 0, "annual_brackets": [
            {"up_to": 60000, "rate": 10}, {"up_to": 120000, "rate": 20}, {"up_to": None, "rate": 30}
        ]}}
        amount = calculate_component(component, None, Decimal("10000"), Decimal("30"), Decimal("0"), Decimal("30"), Decimal("0"), config, Decimal("10000"), Decimal("10000"))
        self.assertEqual(amount, Decimal("1500.00"))

    def test_employer_share_is_displayed_on_both_sides_without_changing_net(self):
        result = PayrollResult(
            earnings_total=Decimal("15000"),
            employee_deductions_total=Decimal("1500"),
            employer_share_total=Decimal("1875"),
            employer_share_display_addition=Decimal("1875"),
            employer_share_display_offset=Decimal("1875"),
            net_pay=Decimal("13500"),
        )
        self.assertEqual(result.displayed_earnings_total, Decimal("16875"))
        self.assertEqual(result.displayed_deductions_total, Decimal("3375"))
        self.assertEqual(result.net_pay, Decimal("13500"))
        result.clean()

    def test_employer_share_must_be_a_paired_display_only_amount(self):
        result = PayrollResult(
            earnings_total=Decimal("15000"),
            employee_deductions_total=Decimal("1500"),
            employer_share_total=Decimal("1875"),
            employer_share_display_addition=Decimal("1875"),
            employer_share_display_offset=Decimal("0"),
            net_pay=Decimal("13500"),
        )
        with self.assertRaises(Exception):
            result.clean()


class EmployeePayrollReportApiTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        self.company = Company.objects.create(
            code="HR-REPORT", name_ar="شركة تقرير المرتبات", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="HQ", name_ar="المركز الرئيسي", is_head_office=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="EMP-001", full_name_ar="موظف اختبار",
            branch=self.branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("10000"), currency=self.currency,
        )
        self.cycle = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1),
            status=PayrollCycle.Status.PAID,
        )
        self.result = PayrollResult.objects.create(
            cycle=self.cycle, employee=self.employee,
            basic_salary_snapshot=Decimal("10000"),
            earnings_total=Decimal("12000"),
            employee_deductions_total=Decimal("1500"),
            employer_share_total=Decimal("1800"),
            employer_share_display_addition=Decimal("1800"),
            employer_share_display_offset=Decimal("1800"),
            net_pay=Decimal("10500"), company_cost=Decimal("13800"),
        )
        PayrollResultLine.objects.create(
            result=self.result, code_snapshot="BASIC", name_snapshot="الراتب الأساسي",
            kind_snapshot="earning", amount=Decimal("10000"),
        )
        PayrollResultLine.objects.create(
            result=self.result, code_snapshot="BONUS", name_snapshot="حافز",
            kind_snapshot="earning", amount=Decimal("2000"),
        )
        employer_component = PayrollComponent.objects.create(
            company=self.company, code="ER-SHARE", name_ar="حصة صاحب العمل",
            kind=PayrollComponent.Kind.EMPLOYER_SHARE, method=PayrollComponent.Method.FIXED,
        )
        PayrollResultLine.objects.create(
            result=self.result, component=employer_component,
            code_snapshot="ER-SHARE", name_snapshot="حصة صاحب العمل",
            kind_snapshot="employer_share", amount=Decimal("1800"), display_only=True,
        )
        PayrollResultLine.objects.create(
            result=self.result, code_snapshot="EMPLOYER_SHARE_DISPLAY",
            name_snapshot="حصة صاحب العمل للعرض", kind_snapshot="earning",
            amount=Decimal("1800"), display_only=True,
        )
        self.user = User.objects.create_user(username="hr_report_user", password="test-password")
        self.user.user_permissions.add(Permission.objects.get(codename="view_payrollcycle"))
        CompanyMembership.objects.create(
            user=self.user, company=self.company, role="accountant", all_branches=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_employee_user_must_have_active_membership_in_the_same_company(self):
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = CompanyMembership.Role.EMPLOYEE
        membership.save(update_fields=("role",))
        serializer = EmployeeSerializer(
            instance=self.employee, data={"user": self.user.pk}, partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.user_id, self.user.pk)

        outsider = User.objects.create_user(username="hr_unlinked_employee_user", password="test-password")
        invalid = EmployeeSerializer(
            instance=self.employee, data={"user": outsider.pk}, partial=True,
        )
        self.assertFalse(invalid.is_valid())
        self.assertIn("user", invalid.errors)

    def test_attendance_cannot_be_changed_or_deleted_after_payroll_is_paid(self):
        self.cycle.status = PayrollCycle.Status.CALCULATED
        self.cycle.save(update_fields=("status", "updated_at"))
        attendance = AttendanceRecord.objects.create(
            employee=self.employee, work_date=date(2026, 1, 15), status=AttendanceRecord.Status.PRESENT,
        )
        self.cycle.status = PayrollCycle.Status.PAID
        self.cycle.save(update_fields=("status", "updated_at"))
        attendance.status = AttendanceRecord.Status.ABSENT
        with self.assertRaises(ValidationError):
            attendance.save()
        with self.assertRaises(ValidationError):
            attendance.delete()
        with self.assertRaises(ValidationError):
            AttendanceRecord.objects.create(
                employee=self.employee, work_date=date(2026, 1, 16), status=AttendanceRecord.Status.PRESENT,
            )

    def test_employee_basic_salary_cannot_be_changed_outside_salary_history(self):
        self.employee.basic_salary = Decimal("12000")
        with self.assertRaises(ValidationError):
            self.employee.save(update_fields=("basic_salary", "updated_at"))

    def test_employee_pay_report_returns_posted_payroll_totals_and_dynamic_components(self):
        response = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-01-31"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["employee_count"], 1)
        employee = response.data["employees"][0]
        self.assertEqual(employee["employee_code"], "EMP-001")
        self.assertEqual(employee["earnings"], Decimal("12000"))
        self.assertEqual(employee["employee_deductions"], Decimal("1500"))
        self.assertEqual(employee["employer_share"], Decimal("1800"))
        self.assertEqual(employee["net_pay"], Decimal("10500"))
        self.assertEqual(employee["company_cost"], Decimal("13800"))
        self.assertEqual(
            {line["code"] for line in employee["components"]},
            {"BASIC", "BONUS", "ER-SHARE"},
        )
        self.assertEqual(len(employee["periods"]), 1)
        period = employee["periods"][0]
        self.assertEqual(period["basic_salary"], Decimal("10000"))
        self.assertEqual(period["earnings"], Decimal("12000"))
        self.assertEqual(period["employee_deductions"], Decimal("1500"))
        self.assertEqual(period["payment_date"], date(2026, 2, 1))
        self.assertEqual(
            {line["code"] for line in period["lines"]},
            {"BASIC", "BONUS"},
        )
        self.assertEqual(period["journal_entries"], [])

    def test_employee_pay_report_excludes_cycles_crossing_selected_year_boundaries(self):
        crossing_cycle = PayrollCycle.objects.create(
            company=self.company,
            period_start=date(2025, 12, 15),
            period_end=date(2026, 1, 15),
            payment_date=date(2026, 1, 15),
            status=PayrollCycle.Status.PAID,
        )
        PayrollResult.objects.create(
            cycle=crossing_cycle, employee=self.employee,
            basic_salary_snapshot=Decimal("20000"),
            earnings_total=Decimal("20000"),
            employee_deductions_total=Decimal("0"),
            employer_share_total=Decimal("0"),
            net_pay=Decimal("20000"),
            company_cost=Decimal("20000"),
        )

        response = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            f"&date_from=2026-01-01&date_to=2026-12-31&employee={self.employee.pk}"
        )
        self.assertEqual(response.status_code, 200, response.data)
        employee = response.data["employees"][0]
        self.assertEqual(employee["cycle_count"], 1)
        self.assertEqual(employee["earnings"], Decimal("12000"))
        self.assertEqual(
            [period["cycle_id"] for period in employee["periods"]],
            [self.cycle.pk],
        )

    def test_bonus_batch_calculates_per_employee_and_requires_approval_before_payroll(self):
        component = PayrollComponent.objects.create(
            company=self.company, code="BONUS-ONE", name_ar="مكافأة أداء",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            default_value=Decimal("500"), is_bonus=True,
        )
        response = self.client.post(
            "/api/hr/bonus-runs/",
            {
                "company": self.company.pk,
                "component": component.pk,
                "effective_date": "2026-02-15",
                "scope": "selected",
                "employee_ids": [self.employee.pk],
                "excluded_employee_ids": [],
                "reason": "مكافأة اختبار",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        run_id = response.data["id"]
        calculated = self.client.post(f"/api/hr/bonus-runs/{run_id}/calculate/", {}, format="json")
        self.assertEqual(calculated.status_code, 200, calculated.data)
        self.assertEqual(calculated.data["status"], EmployeeBonusRun.Status.CALCULATED)
        self.assertEqual(len(calculated.data["lines"]), 1)
        self.assertEqual(Decimal(calculated.data["lines"][0]["amount"]), Decimal("500.00"))

        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = CompanyMembership.Role.ADMIN
        membership.save(update_fields=("role",))
        approved = self.client.post(f"/api/hr/bonus-runs/{run_id}/approve/", {}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], EmployeeBonusRun.Status.APPROVED)

        february = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 2, 1),
            period_end=date(2026, 2, 28), payment_date=date(2026, 3, 1),
        )
        payroll = self.client.post(f"/api/hr/payroll-cycles/{february.pk}/calculate/", {}, format="json")
        self.assertEqual(payroll.status_code, 200, payroll.data)
        result = PayrollResult.objects.get(cycle=february, employee=self.employee)
        self.assertEqual(result.earnings_total, Decimal("10500.00"))
        self.assertTrue(result.lines.filter(code_snapshot=f"BONUS-{run_id}", amount=Decimal("500.00")).exists())
        run = EmployeeBonusRun.objects.get(pk=run_id)
        self.assertEqual(run.payroll_cycle_id, february.pk)

        march = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 3, 1),
            period_end=date(2026, 3, 31), payment_date=date(2026, 4, 1),
        )
        march_result = self.client.post(f"/api/hr/payroll-cycles/{march.pk}/calculate/", {}, format="json")
        self.assertEqual(march_result.status_code, 200, march_result.data)
        march_employee_result = PayrollResult.objects.get(cycle=march, employee=self.employee)
        self.assertEqual(march_employee_result.earnings_total, Decimal("10000.00"))
        self.assertFalse(march_employee_result.lines.filter(code_snapshot=f"BONUS-{run_id}").exists())

        february.status = PayrollCycle.Status.PAYMENT_PENDING
        february.save(update_fields=("status", "updated_at"))
        report = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            "&date_from=2026-02-01&date_to=2026-02-28"
            f"&employee={self.employee.pk}"
        )
        self.assertEqual(report.status_code, 200, report.data)
        annual_row = report.data["employees"][0]
        self.assertEqual(annual_row["cycle_count"], 1)
        self.assertEqual(annual_row["earnings"], Decimal("10500.00"))
        self.assertEqual(annual_row["net_pay"], Decimal("10500.00"))
        self.assertEqual(
            [line["code"] for line in annual_row["periods"][0]["lines"]],
            ["BASIC", f"BONUS-{run_id}"],
        )
        self.assertEqual(annual_row["periods"][0]["cycle_id"], february.pk)


    def test_bonus_all_scope_excludes_resigned_and_retired_without_service_dates(self):
        resigned = Employee.objects.create(
            company=self.company, code="EMP-RESIGNED-NO-DATE",
            full_name_ar="موظف مستقيل بلا تاريخ", branch=self.branch,
            hire_date=date(2025, 1, 1), basic_salary=Decimal("9000"),
            currency=self.currency, status=Employee.Status.RESIGNED,
            employment_status=Employee.EmploymentStatus.RESIGNED,
        )
        retired = Employee.objects.create(
            company=self.company, code="EMP-RETIRED-NO-DATE",
            full_name_ar="موظف معاش بلا تاريخ", branch=self.branch,
            hire_date=date(2025, 1, 1), basic_salary=Decimal("9000"),
            currency=self.currency, status=Employee.Status.RETIRED,
            employment_status=Employee.EmploymentStatus.RETIRED,
        )
        component = PayrollComponent.objects.create(
            company=self.company, code="BONUS-ALL-STATUS", name_ar="مكافأة كل العاملين",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            default_value=Decimal("250"), is_bonus=True,
        )
        created = self.client.post(
            "/api/hr/bonus-runs/",
            {
                "company": self.company.pk, "component": component.pk,
                "effective_date": "2026-02-15", "scope": "all",
                "employee_ids": [], "excluded_employee_ids": [],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        calculated = self.client.post(
            f"/api/hr/bonus-runs/{created.data['id']}/calculate/", {}, format="json",
        )
        self.assertEqual(calculated.status_code, 200, calculated.data)
        self.assertEqual(
            [line["employee_id"] for line in calculated.data["lines"]],
            [self.employee.pk],
        )
        self.assertFalse(EmployeeBonusLine.objects.filter(
            run_id=created.data["id"], employee_id__in=(resigned.pk, retired.pk),
        ).exists())

    def test_bonus_duplicate_for_same_employee_component_and_date_is_rejected(self):
        component = PayrollComponent.objects.create(
            company=self.company, code="BONUS-DUPLICATE", name_ar="مكافأة لا تتكرر",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            default_value=Decimal("300"), is_bonus=True,
        )
        payload = {
            "company": self.company.pk, "component": component.pk,
            "effective_date": "2026-02-15", "scope": "selected",
            "employee_ids": [self.employee.pk], "excluded_employee_ids": [],
        }
        first = self.client.post("/api/hr/bonus-runs/", payload, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        calculated = self.client.post(
            f"/api/hr/bonus-runs/{first.data['id']}/calculate/", {}, format="json",
        )
        self.assertEqual(calculated.status_code, 200, calculated.data)
        self.assertEqual(EmployeeBonusLine.objects.filter(run_id=first.data["id"]).count(), 1)

        second = self.client.post("/api/hr/bonus-runs/", payload, format="json")
        self.assertEqual(second.status_code, 201, second.data)
        duplicate = self.client.post(
            f"/api/hr/bonus-runs/{second.data['id']}/calculate/", {}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.assertFalse(EmployeeBonusLine.objects.filter(run_id=second.data["id"]).exists())
        first_run = EmployeeBonusRun.objects.get(pk=first.data["id"])
        second_run = EmployeeBonusRun.objects.get(pk=second.data["id"])
        self.assertEqual(first_run.status, EmployeeBonusRun.Status.CALCULATED)
        self.assertEqual(second_run.status, EmployeeBonusRun.Status.DRAFT)

    def test_bonus_respects_full_unpaid_leave_and_is_not_paid(self):
        self.employee.employment_status = Employee.EmploymentStatus.UNPAID_LEAVE
        self.employee.save(update_fields=("employment_status", "updated_at"))
        component = PayrollComponent.objects.create(
            company=self.company, code="BONUS-UNPAID", name_ar="مكافأة أثناء الإجازة",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            default_value=Decimal("500"), is_bonus=True, pay_during_unpaid_leave=False,
        )
        created = self.client.post(
            "/api/hr/bonus-runs/",
            {
                "company": self.company.pk, "component": component.pk,
                "effective_date": "2026-02-15", "scope": "selected",
                "employee_ids": [self.employee.pk], "excluded_employee_ids": [],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        run_id = created.data["id"]
        calculated_bonus = self.client.post(
            f"/api/hr/bonus-runs/{run_id}/calculate/", {}, format="json",
        )
        self.assertEqual(calculated_bonus.status_code, 200, calculated_bonus.data)
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = CompanyMembership.Role.ADMIN
        membership.save(update_fields=("role",))
        approved = self.client.post(f"/api/hr/bonus-runs/{run_id}/approve/", {}, format="json")
        self.assertEqual(approved.status_code, 200, approved.data)

        february = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 2, 1),
            period_end=date(2026, 2, 28), payment_date=date(2026, 3, 1),
        )
        payroll = self.client.post(
            f"/api/hr/payroll-cycles/{february.pk}/calculate/", {}, format="json",
        )
        self.assertEqual(payroll.status_code, 200, payroll.data)
        result = PayrollResult.objects.get(cycle=february, employee=self.employee)
        self.assertEqual(result.earnings_total, Decimal("0.00"))
        self.assertFalse(result.lines.filter(code_snapshot=f"BONUS-{run_id}").exists())

    def test_bonus_percentage_and_day_methods_use_effective_salary(self):
        cases = (
            ("BONUS-PCT", PayrollComponent.Method.PERCENT_BASIC, "10", Decimal("1000.00")),
            ("BONUS-DAY", PayrollComponent.Method.PER_DAY, "3", Decimal("1000.00")),
        )
        for code, method, value, expected in cases:
            component = PayrollComponent.objects.create(
                company=self.company, code=code, name_ar=code,
                kind=PayrollComponent.Kind.EARNING, method=method,
                default_value=Decimal(value), is_bonus=True,
            )
            run = EmployeeBonusRun.objects.create(
                company=self.company, number=f"TEST-{code}", component=component,
                effective_date=date(2026, 2, 15), scope=EmployeeBonusRun.Scope.SELECTED,
                employee_ids=[self.employee.pk],
            )
            response = self.client.post(f"/api/hr/bonus-runs/{run.pk}/calculate/", {}, format="json")
            self.assertEqual(response.status_code, 200, response.data)
            line = EmployeeBonusLine.objects.get(run=run, employee=self.employee)
            self.assertEqual(line.basic_salary_snapshot, Decimal("10000"))
            self.assertEqual(line.amount, expected)


    def test_bonus_comprehensive_reward_scope_selects_only_that_employee_group(self):
        comprehensive = Employee.objects.create(
            company=self.company, code="EMP-002", full_name_ar="موظف مكافأة شاملة",
            branch=self.branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("8000"), currency=self.currency,
            employment_status=Employee.EmploymentStatus.COMPREHENSIVE_REWARD,
        )
        component = PayrollComponent.objects.create(
            company=self.company, code="BONUS-COMP", name_ar="مكافأة شاملة",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            default_value=Decimal("250"), is_bonus=True,
        )
        created = self.client.post(
            "/api/hr/bonus-runs/",
            {
                "company": self.company.pk, "component": component.pk,
                "effective_date": "2026-02-15", "scope": "comprehensive_reward",
                "employee_ids": [], "excluded_employee_ids": [],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        calculated = self.client.post(
            f"/api/hr/bonus-runs/{created.data['id']}/calculate/", {}, format="json",
        )
        self.assertEqual(calculated.status_code, 200, calculated.data)
        self.assertEqual(
            [line["employee_id"] for line in calculated.data["lines"]],
            [comprehensive.pk],
        )


    def test_statutory_payroll_reports_split_tax_insurance_and_loan_lines(self):
        employee_insurance = PayrollComponent.objects.create(
            company=self.company, code="EMP-INS", name_ar="تأمينات الموظف",
            kind=PayrollComponent.Kind.DEDUCTION, method=PayrollComponent.Method.EMPLOYEE_INSURANCE,
        )
        employer_insurance = PayrollComponent.objects.create(
            company=self.company, code="ER-INS", name_ar="تأمينات الشركة",
            kind=PayrollComponent.Kind.EMPLOYER_SHARE, method=PayrollComponent.Method.EMPLOYER_INSURANCE,
        )
        tax = PayrollComponent.objects.create(
            company=self.company, code="PAY-TAX", name_ar="ضريبة المرتبات",
            kind=PayrollComponent.Kind.DEDUCTION, method=PayrollComponent.Method.PROGRESSIVE_TAX,
        )
        PayrollResultLine.objects.create(
            result=self.result, component=employee_insurance, code_snapshot="EMP-INS",
            name_snapshot="تأمينات الموظف", kind_snapshot="deduction", amount=Decimal("500"),
            calculation_snapshot={"method": "employee_insurance", "insurance_base": "10000"},
        )
        PayrollResultLine.objects.create(
            result=self.result, component=employer_insurance, code_snapshot="ER-INS",
            name_snapshot="تأمينات الشركة", kind_snapshot="employer_share", amount=Decimal("800"),
            calculation_snapshot={"method": "employer_insurance", "insurance_base": "10000"},
        )
        PayrollResultLine.objects.create(
            result=self.result, component=tax, code_snapshot="PAY-TAX",
            name_snapshot="ضريبة المرتبات", kind_snapshot="deduction", amount=Decimal("700"),
            calculation_snapshot={"method": "progressive_tax", "taxable_base": "9000"},
        )
        PayrollResultLine.objects.create(
            result=self.result, code_snapshot="LOAN-1-1", name_snapshot="قسط سلفة",
            kind_snapshot="deduction", amount=Decimal("1000"),
            calculation_snapshot={"loan_id": 1, "installment_id": 1, "due_date": "2026-01-20"},
        )
        base_url = "/api/hr/payroll-cycles/statutory-report/?company={}&date_from=2026-01-01&date_to=2026-01-31&report_type="
        tax_report = self.client.get(base_url.format(self.company.pk) + "tax")
        insurance_report = self.client.get(base_url.format(self.company.pk) + "insurance")
        loans_report = self.client.get(base_url.format(self.company.pk) + "loans")
        self.assertEqual(tax_report.status_code, 200, tax_report.data)
        self.assertEqual(insurance_report.status_code, 200, insurance_report.data)
        self.assertEqual(loans_report.status_code, 200, loans_report.data)
        self.assertEqual(tax_report.data["rows"][0]["amount"], Decimal("700"))
        self.assertEqual(tax_report.data["rows"][0]["base_amount"], "9000")
        self.assertEqual({row["share_type"] for row in insurance_report.data["rows"]}, {"employee", "employer"})
        self.assertEqual(sum(row["amount"] for row in insurance_report.data["rows"]), Decimal("1300"))
        self.assertEqual(loans_report.data["rows"][0]["installment_id"], 1)
        self.assertEqual(loans_report.data["rows"][0]["amount"], Decimal("1000"))

    def test_payroll_reconciliation_report_checks_posted_journal_balance(self):
        fiscal_year = FiscalYear.objects.create(
            company=self.company, name="2026", start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        debit_account = ChartOfAccount.objects.create(
            company=self.company, code="HR-REC-DR", name_ar="مصروف مرتبات", nature="expense",
            is_group=False, allow_posting=True,
        )
        credit_account = ChartOfAccount.objects.create(
            company=self.company, code="HR-REC-CR", name_ar="مستحقات مرتبات", nature="liability",
            is_group=False, allow_posting=True,
        )
        entry = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=fiscal_year, entry_number="HR-REC-001",
            entry_date=date(2026, 1, 31), description="قيد مرتبات اختبار", source_type=JournalEntry.Source.PAYROLL,
            status=JournalEntry.Status.DRAFT,
        )
        JournalLine.objects.create(entry=entry, account=debit_account, debit=Decimal("10500"), credit=Decimal("0"))
        JournalLine.objects.create(entry=entry, account=credit_account, debit=Decimal("0"), credit=Decimal("10500"))
        JournalEntry.objects.filter(pk=entry.pk).update(status=JournalEntry.Status.POSTED)
        PayrollPosting.objects.create(cycle=self.cycle, branch=self.branch, journal_entry=entry)
        response = self.client.get(
            f"/api/hr/payroll-cycles/statutory-report/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-01-31&report_type=reconciliation"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["row_count"], 1)
        row = response.data["rows"][0]
        self.assertEqual(row["debit"], Decimal("10500"))
        self.assertEqual(row["credit"], Decimal("10500"))
        self.assertEqual(row["difference"], Decimal("0"))
        self.assertTrue(row["balanced"])

    def test_employee_component_assignment_rejects_overlapping_effective_dates(self):
        component = PayrollComponent.objects.create(
            company=self.company, code="BONUS-OVERLAP", name_ar="بدل ثابت",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
        )
        first = self.client.post("/api/hr/employee-components/", {
            "employee": self.employee.pk, "component": component.pk, "value": "500",
            "effective_from": "2026-01-01", "effective_to": "2026-12-31", "is_active": True,
        }, format="json")
        second = self.client.post("/api/hr/employee-components/", {
            "employee": self.employee.pk, "component": component.pk, "value": "700",
            "effective_from": "2026-06-01", "effective_to": "2027-01-31", "is_active": True,
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 400, second.data)
        self.assertEqual(EmployeeComponent.objects.filter(employee=self.employee, component=component).count(), 1)

    def test_employee_loan_disbursement_posts_treasury_payment_and_activates_installments(self):
        FiscalYear.objects.create(
            company=self.company, name="2026",
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        receivable = ChartOfAccount.objects.create(
            company=self.company, code="HR-LOAN-REC", name_ar="ذمم سلف الموظفين",
            nature="asset", is_group=False, allow_posting=True,
        )
        cash = ChartOfAccount.objects.create(
            company=self.company, code="HR-LOAN-CASH", name_ar="خزينة السلف",
            nature="asset", is_group=False, allow_posting=True,
        )
        treasury = TreasuryAccount.objects.create(
            company=self.company, branch=self.branch, account=cash,
            kind=TreasuryAccount.Kind.CASH, code="HR-LOAN-CASH",
            name_ar="خزينة السلف", currency_code="EGP",
            opening_balance=Decimal("10000"),
        )
        created = self.client.post("/api/hr/employee-loans/create-with-schedule/", {
            "employee": self.employee.pk, "reference": "LOAN-DISBURSE-001",
            "issue_date": "2026-04-01", "principal": "2000",
            "installment_count": 2, "installment_amount": "1000",
            "receivable_account": receivable.pk, "notes": "",
            "installments": [
                {"due_date": "2026-05-01", "amount": "1000"},
                {"due_date": "2026-06-01", "amount": "1000"},
            ],
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["status"], EmployeeLoan.Status.DRAFT)
        loan_id = created.data["id"]

        disbursed = self.client.post(
            f"/api/hr/employee-loans/{loan_id}/disburse/",
            {"treasury_account": treasury.pk}, format="json",
        )
        self.assertEqual(disbursed.status_code, 200, disbursed.data)
        self.assertEqual(disbursed.data["status"], EmployeeLoan.Status.ACTIVE)
        self.assertIsNotNone(disbursed.data["disbursement_transaction"])
        self.assertIsNotNone(disbursed.data["disbursed_at"])
        loan = EmployeeLoan.objects.get(pk=loan_id)
        treasury_doc = loan.disbursement_transaction
        self.assertEqual(treasury_doc.status, TreasuryTransaction.Status.POSTED)
        self.assertEqual(treasury_doc.amount, Decimal("2000.0000"))
        self.assertEqual(treasury_doc.journal_entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(
            list(treasury_doc.journal_entry.lines.order_by("account_id").values_list("account_id", "debit", "credit")),
            [(receivable.pk, Decimal("2000.0000"), Decimal("0.0000")), (cash.pk, Decimal("0.0000"), Decimal("2000.0000"))],
        )

    def test_manual_loan_installments_cannot_exceed_loan_principal(self):
        loan = EmployeeLoan.objects.create(
            employee=self.employee, reference="LOAN-CAP", issue_date=date(2026, 1, 1),
            principal=Decimal("200"), installment_count=2, installment_amount=Decimal("100"),
            outstanding_balance=Decimal("200"),
        )
        first = self.client.post("/api/hr/loan-installments/", {
            "loan": loan.pk, "due_date": "2026-05-01", "amount": "100",
        }, format="json")
        over = self.client.post("/api/hr/loan-installments/", {
            "loan": loan.pk, "due_date": "2026-06-01", "amount": "101",
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(over.status_code, 400, over.data)
        self.assertEqual(LoanInstallment.objects.filter(loan=loan).count(), 1)

    def test_manager_can_delete_employee_only_when_no_linked_hr_records_exist(self):
        manager = User.objects.create_user(username="hr_employee_delete_manager", password="test-password")
        CompanyMembership.objects.create(
            user=manager, company=self.company, role="admin", all_branches=True,
        )
        removable = Employee.objects.create(
            company=self.company, code="EMP-DELETE", full_name_ar="موظف للحذف",
            branch=self.branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("5000"), currency=self.currency,
        )
        linked = Employee.objects.create(
            company=self.company, code="EMP-LINKED", full_name_ar="موظف مرتبط",
            branch=self.branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("5000"), currency=self.currency,
        )
        AttendanceRecord.objects.create(
            employee=linked, work_date=date(2026, 4, 1), status=AttendanceRecord.Status.PRESENT,
        )
        self.client.force_authenticate(manager)
        deleted = self.client.delete(f"/api/hr/employees/{removable.pk}/")
        blocked = self.client.delete(f"/api/hr/employees/{linked.pk}/")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(blocked.status_code, 400, blocked.data)
        self.assertTrue(Employee.objects.filter(pk=linked.pk).exists())

    def test_manager_can_reject_pending_leave_request(self):
        leave = LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 4, 1), end_date=date(2026, 4, 2),
            days=Decimal("2"),
        )
        manager = User.objects.create_user(username="hr_leave_manager", password="test-password")
        CompanyMembership.objects.create(
            user=manager, company=self.company, role="admin", all_branches=True,
        )
        self.client.force_authenticate(manager)
        response = self.client.post(f"/api/hr/leave-requests/{leave.pk}/reject/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.REJECTED)
        self.assertEqual(leave.approved_by_id, manager.pk)
        self.assertIsNotNone(leave.approved_at)
        self.assertEqual(response.data["approved_by_name"], manager.username)

    def test_payroll_rule_set_rejects_malformed_numeric_configuration(self):
        response = self.client.post("/api/hr/payroll-rule-sets/", {
            "company": self.company.pk, "country": self.company.country,
            "name": "قواعد غير صالحة", "effective_from": "2026-01-01",
            "configuration": {"monthly_daily_divisor": "abc"},
            "is_active": True,
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(PayrollRuleSet.objects.filter(company=self.company, name="قواعد غير صالحة").exists())

    def test_employee_pay_report_respects_period_and_rejects_invalid_dates(self):
        outside = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            "&date_from=2026-02-01&date_to=2026-02-28"
        )
        invalid = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            "&date_from=2026-02-28&date_to=2026-02-01"
        )
        self.assertEqual(outside.status_code, 200)
        self.assertEqual(outside.data["employee_count"], 0)
        self.assertEqual(invalid.status_code, 400)

    def test_employee_pay_report_can_be_filtered_to_one_authorized_employee(self):
        response = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            f"&date_from=2026-01-01&date_to=2026-01-31&employee={self.employee.pk}"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["employee_count"], 1)
        self.assertEqual(response.data["employees"][0]["employee_id"], self.employee.pk)

        invalid = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-01-31&employee=not-a-number"
        )
        self.assertEqual(invalid.status_code, 400)

    def test_employee_pay_report_does_not_expose_other_company(self):
        other_currency = Currency.objects.get_or_create(code="SAR", defaults={"name_ar": "ريال سعودي"})[0]
        other = Company.objects.create(
            code="HR-OTHER", name_ar="شركة أخرى", country="SA",
            activity="service", base_currency=other_currency,
        )
        response = self.client.get(
            f"/api/hr/payroll-cycles/employee-pay-report/?company={other.pk}"
            "&date_from=2026-01-01&date_to=2026-01-31"
        )
        self.assertEqual(response.status_code, 403)

    def test_salary_history_records_previous_salary_and_updates_current_salary(self):
        response = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk,
            "effective_date": "2026-02-01",
            "new_salary": "11000",
            "change_type": "annual_raise",
            "reason": "زيادة سنوية",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.employee.refresh_from_db()
        self.assertEqual(Decimal(response.data["previous_salary"]), Decimal("10000"))
        self.assertEqual(self.employee.basic_salary, Decimal("11000"))

    def test_salary_history_records_cannot_be_edited_or_deleted(self):
        response = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk,
            "effective_date": "2026-04-01",
            "new_salary": "11500",
            "change_type": "adjustment",
            "reason": "تعديل موثق",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        history = EmployeeSalaryHistory.objects.get(pk=response.data["id"])
        history.reason = "تغيير غير موثق"
        with self.assertRaises(ValidationError):
            history.save()
        with self.assertRaises(ValidationError):
            history.delete()
        history.refresh_from_db()
        self.assertEqual(history.reason, "تعديل موثق")
        self.assertEqual(EmployeeSalaryHistory.objects.filter(employee=self.employee).count(), 1)

    def test_salary_history_rejects_negative_salary_and_duplicate_effective_date(self):
        negative = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk, "effective_date": "2026-02-01",
            "new_salary": "-1", "change_type": "adjustment",
        }, format="json")
        self.assertEqual(negative.status_code, 400)
        first = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk, "effective_date": "2026-03-01",
            "new_salary": "10500", "change_type": "annual_raise",
        }, format="json")
        duplicate = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk, "effective_date": "2026-03-01",
            "new_salary": "10800", "change_type": "adjustment",
        }, format="json")
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(duplicate.status_code, 400)

    def test_future_salary_change_does_not_change_current_employee_salary(self):
        response = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk, "effective_date": "2099-01-01",
            "new_salary": "12000", "change_type": "annual_raise",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.basic_salary, Decimal("10000"))
        self.assertEqual(salary_for_date(self.employee, date(2098, 12, 31)), Decimal("10000"))
        self.assertEqual(salary_for_date(self.employee, date(2099, 1, 1)), Decimal("12000"))

    def test_backdated_salary_change_preserves_latest_salary_as_of_today(self):
        newer = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk, "effective_date": "2026-03-01",
            "new_salary": "12000", "change_type": "annual_raise",
        }, format="json")
        older = self.client.post("/api/hr/salary-history/", {
            "employee": self.employee.pk, "effective_date": "2026-02-01",
            "new_salary": "11000", "change_type": "annual_raise",
        }, format="json")
        self.assertEqual(newer.status_code, 201, newer.data)
        self.assertEqual(older.status_code, 201, older.data)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.basic_salary, Decimal("12000"))
        self.assertEqual(salary_for_date(self.employee, date(2026, 11, 22)), Decimal("12000"))


    def test_leave_request_api_records_authenticated_creator(self):
        manager = User.objects.create_user(username="hr_leave_creator", password="test-password")
        CompanyMembership.objects.create(user=manager, company=self.company, role="admin", all_branches=True)
        self.client.force_authenticate(manager)
        created = self.client.post("/api/hr/leave-requests/", {
            "employee": self.employee.pk, "kind": LeaveRequest.Kind.ANNUAL,
            "start_date": "2026-10-01", "end_date": "2026-10-02", "days": "2",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        leave = LeaveRequest.objects.get(pk=created.data["id"])
        self.assertEqual(leave.created_by_id, manager.pk)
        self.assertEqual(created.data["created_by_name"], manager.username)
        self.assertIsNone(created.data["approved_at"])

    def test_leave_request_creator_cannot_approve_or_reject_own_request(self):
        from audit.models import AuditEvent
        manager = User.objects.create_user(username="hr_leave_self_manager", password="test-password")
        CompanyMembership.objects.create(user=manager, company=self.company, role="admin", all_branches=True)
        leave = LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 5, 1), end_date=date(2026, 5, 2),
            days=Decimal("2"), created_by=manager,
        )
        self.client.force_authenticate(manager)
        approved = self.client.post(f"/api/hr/leave-requests/{leave.pk}/approve/", {}, format="json")
        self.assertEqual(approved.status_code, 403)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)
        rejected = self.client.post(f"/api/hr/leave-requests/{leave.pk}/reject/", {}, format="json")
        self.assertEqual(rejected.status_code, 403)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)
        self.assertFalse(AuditEvent.objects.filter(resource="hr.leave.self_approval_override", object_id=str(leave.pk)).exists())

    def test_employee_login_cannot_approve_or_reject_own_leave_created_by_hr(self):
        manager = User.objects.create_user(username="hr_employee_linked", password="test-password")
        CompanyMembership.objects.create(user=manager, company=self.company, role="admin", all_branches=True)
        self.employee.user = manager
        self.employee.save(update_fields=("user",))
        hr_creator = User.objects.create_user(username="hr_leave_proxy_creator", password="test-password")
        leave = LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 8, 1), end_date=date(2026, 8, 2),
            days=Decimal("2"), created_by=hr_creator,
        )
        self.client.force_authenticate(manager)
        approved = self.client.post(f"/api/hr/leave-requests/{leave.pk}/approve/", {}, format="json")
        rejected = self.client.post(f"/api/hr/leave-requests/{leave.pk}/reject/", {}, format="json")
        self.assertEqual(approved.status_code, 403)
        self.assertEqual(rejected.status_code, 403)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)

    def test_superuser_cannot_override_leave_self_approval_even_with_reason(self):
        from audit.models import AuditEvent
        root = User.objects.create_superuser(username="hr_leave_root", email="root@example.test", password="test-password")
        leave = LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 6, 1), end_date=date(2026, 6, 2),
            days=Decimal("2"), created_by=root,
        )
        self.client.force_authenticate(root)
        denied = self.client.post(
            f"/api/hr/leave-requests/{leave.pk}/approve/",
            {"self_approval_override_reason": "حالة طارئة موثقة من الإدارة العليا"},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)
        leave.refresh_from_db()
        self.assertEqual(leave.status, LeaveRequest.Status.PENDING)
        self.assertIsNone(leave.approved_by_id)
        self.assertFalse(AuditEvent.objects.filter(
            resource="hr.leave.self_approval_override", object_id=str(leave.pk)
        ).exists())

    def test_payroll_cycle_creator_cannot_approve_own_cycle(self):
        manager = User.objects.create_user(username="hr_payroll_self_manager", password="test-password")
        CompanyMembership.objects.create(user=manager, company=self.company, role="admin", all_branches=True)
        cycle = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 7, 1),
            period_end=date(2026, 7, 31), payment_date=date(2026, 8, 1),
            status=PayrollCycle.Status.REVIEW, created_by=manager,
        )
        self.client.force_authenticate(manager)
        denied = self.client.post(f"/api/hr/payroll-cycles/{cycle.pk}/approve/", {}, format="json")
        self.assertEqual(denied.status_code, 403)
        cycle.refresh_from_db()
        self.assertEqual(cycle.status, PayrollCycle.Status.REVIEW)
        self.assertIsNone(cycle.approved_by_id)

    def test_superuser_cannot_override_payroll_self_approval_even_with_reason(self):
        from audit.models import AuditEvent
        root = User.objects.create_superuser(username="hr_payroll_root", email="payroll-root@example.test", password="test-password")
        cycle = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 9, 1),
            period_end=date(2026, 9, 30), payment_date=date(2026, 10, 1),
            status=PayrollCycle.Status.REVIEW, created_by=root,
        )
        self.client.force_authenticate(root)
        denied = self.client.post(
            f"/api/hr/payroll-cycles/{cycle.pk}/approve/",
            {"self_approval_override_reason": "اعتماد استثنائي بسبب تعذر حضور المدير المالي"},
            format="json",
        )
        self.assertEqual(denied.status_code, 403)
        cycle.refresh_from_db()
        self.assertEqual(cycle.status, PayrollCycle.Status.REVIEW)
        self.assertIsNone(cycle.approved_by_id)
        self.assertFalse(AuditEvent.objects.filter(
            resource="hr.payroll.self_approval_override", object_id=str(cycle.pk)
        ).exists())


class PayrollTaxPostingTests(TestCase):
    def test_progressive_tax_without_component_account_uses_company_tax_payable_role(self):
        currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        company = Company.objects.create(
            code="HR-TAX", name_ar="شركة اختبار ضريبة المرتبات", country="EG",
            activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="HQ", name_ar="المركز الرئيسي", is_head_office=True,
        )
        FiscalYear.objects.create(
            company=company, name="2026", start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        actor = User.objects.create_user(username="payroll-tax-poster", password="test-password")
        employee = Employee.objects.create(
            company=company, code="EMP-TAX", full_name_ar="موظف ضريبة",
            branch=branch, hire_date=date(2026, 1, 1), basic_salary=Decimal("1000"), currency=currency,
        )
        cycle = PayrollCycle.objects.create(
            company=company, period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
            payment_date=date(2026, 2, 1), status=PayrollCycle.Status.APPROVED,
        )
        accounts = {
            "payroll_expense": ("6100", "مصروف المرتبات", ChartOfAccount.Nature.EXPENSE),
            "payroll_payable": ("2200", "مرتبات مستحقة", ChartOfAccount.Nature.LIABILITY),
            "payroll_tax_payable": ("2210", "ضريبة المرتبات المستحقة", ChartOfAccount.Nature.LIABILITY),
        }
        for role, (code, name, nature) in accounts.items():
            account = ChartOfAccount.objects.create(company=company, code=code, name_ar=name, nature=nature)
            AccountRole.objects.create(company=company, role=role, account=account)
        tax_account = AccountRole.objects.get(company=company, role="payroll_tax_payable").account
        tax_component = PayrollComponent.objects.create(
            company=company, code="TAX", name_ar="ضريبة المرتبات",
            kind=PayrollComponent.Kind.DEDUCTION,
            method=PayrollComponent.Method.PROGRESSIVE_TAX,
        )
        result = PayrollResult.objects.create(
            cycle=cycle, employee=employee, basic_salary_snapshot=Decimal("1000"),
            earnings_total=Decimal("1000"), employee_deductions_total=Decimal("100"),
            net_pay=Decimal("900"), company_cost=Decimal("1000"),
        )
        PayrollResultLine.objects.create(
            result=result, code_snapshot="BASIC", name_snapshot="الراتب الأساسي",
            kind_snapshot="earning", amount=Decimal("1000"),
        )
        PayrollResultLine.objects.create(
            result=result, component=tax_component, code_snapshot="TAX",
            name_snapshot="ضريبة المرتبات", kind_snapshot="deduction", amount=Decimal("100"),
        )

        posted = post_payroll_cycle(cycle.pk, actor)
        self.assertEqual(posted["status"], PayrollCycle.Status.POSTED)
        tax_line = JournalEntry.objects.get(pk=posted["postings"][0]["journal_entry_id"]).lines.get(account=tax_account)
        self.assertEqual(tax_line.credit, Decimal("100.0000"))
        self.assertEqual(tax_line.debit, Decimal("0.0000"))


    def test_prepared_payroll_payment_cannot_be_changed_and_completion_rechecks_amount(self):
        currency = Currency.objects.get_or_create(code="EGP", defaults={"name_ar": "جنيه مصري"})[0]
        company = Company.objects.create(
            code="HR-PAY-GUARD", name_ar="شركة حماية صرف المرتبات", country="EG",
            activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="HQ", name_ar="المركز الرئيسي", is_head_office=True,
        )
        year = FiscalYear.objects.create(
            company=company, name="2026", start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        actor = User.objects.create_user(username="payroll-payment-guard", password="test-password")
        employee = Employee.objects.create(
            company=company, code="EMP-PAY", full_name_ar="موظف صرف",
            branch=branch, hire_date=date(2026, 1, 1), basic_salary=Decimal("1000"), currency=currency,
        )
        cycle = PayrollCycle.objects.create(
            company=company, period_start=date(2026, 1, 1), period_end=date(2026, 1, 31),
            payment_date=date(2026, 2, 1), status=PayrollCycle.Status.APPROVED,
        )
        role_accounts = {
            "payroll_expense": ("6101", "مصروف المرتبات", ChartOfAccount.Nature.EXPENSE),
            "payroll_payable": ("2201", "مرتبات مستحقة", ChartOfAccount.Nature.LIABILITY),
        }
        for role, (code, name, nature) in role_accounts.items():
            account = ChartOfAccount.objects.create(company=company, code=code, name_ar=name, nature=nature)
            AccountRole.objects.create(company=company, role=role, account=account)
        PayrollResult.objects.create(
            cycle=cycle, employee=employee, basic_salary_snapshot=Decimal("1000"),
            earnings_total=Decimal("1000"), employee_deductions_total=Decimal("100"),
            net_pay=Decimal("900"), company_cost=Decimal("1000"),
        )
        result = cycle.results.get()
        PayrollResultLine.objects.create(
            result=result, code_snapshot="BASIC", name_snapshot="الراتب الأساسي",
            kind_snapshot="earning", amount=Decimal("1000"),
        )
        deduction_component = PayrollComponent.objects.create(
            company=company, code="OTHER-DEDUCTION", name_ar="خصم",
            kind=PayrollComponent.Kind.DEDUCTION, method=PayrollComponent.Method.FIXED,
            payable_account=AccountRole.objects.get(company=company, role="payroll_payable").account,
        )
        PayrollResultLine.objects.create(
            result=result, component=deduction_component, code_snapshot="OTHER-DEDUCTION",
            name_snapshot="خصم", kind_snapshot="deduction", amount=Decimal("100"),
        )
        post_payroll_cycle(cycle.pk, actor)
        cycle.refresh_from_db()
        cycle.status = PayrollCycle.Status.PAYMENT_PENDING
        cycle.save(update_fields=("status", "updated_at"))
        posting = cycle.postings.get()
        bank_gl = ChartOfAccount.objects.create(
            company=company, code="1111", name_ar="بنك المرتبات", nature=ChartOfAccount.Nature.ASSET,
        )
        bank = TreasuryAccount.objects.create(
            company=company, branch=branch, account=bank_gl, kind=TreasuryAccount.Kind.BANK,
            code="BANK-PAY-GUARD", name_ar="بنك المرتبات", currency_code="EGP",
            opening_balance=Decimal("5000"),
        )
        payroll_payable = AccountRole.objects.get(company=company, role="payroll_payable").account
        document = TreasuryTransaction.objects.create(
            company=company, branch=branch, fiscal_year=year, source_account=bank,
            counter_account=payroll_payable, kind=TreasuryTransaction.Kind.PAYMENT,
            document_number="PAY-GUARD-1", transaction_date=date(2026, 2, 1),
            amount=Decimal("900"), description="صرف مرتبات",
        )
        posting.payment_treasury_transaction = document
        posting.save(update_fields=("payment_treasury_transaction",))

        document.amount = Decimal("899")
        with self.assertRaises(ValidationError):
            document.save()
        TreasuryTransaction.objects.filter(pk=document.pk).update(amount=Decimal("899"))
        with self.assertRaises(ValidationError):
            complete_payroll_payment(cycle.pk, actor)
        cycle.refresh_from_db()
        self.assertEqual(cycle.status, PayrollCycle.Status.PAYMENT_PENDING)
        self.assertIsNone(posting.payment_journal_entry_id)

        cancelled = cancel_payroll_payment_preparation(cycle.pk, actor)
        cycle.refresh_from_db()
        posting.refresh_from_db()
        document.refresh_from_db()
        self.assertEqual(cancelled["status"], PayrollCycle.Status.POSTED)
        self.assertEqual(cycle.status, PayrollCycle.Status.POSTED)
        self.assertEqual(document.status, TreasuryTransaction.Status.VOID)
        self.assertIsNone(posting.payment_treasury_transaction_id)
        self.assertIsNone(posting.payment_journal_entry_id)

        prepared_again = prepare_payroll_payment(cycle.pk, bank.pk, actor)
        cycle.refresh_from_db()
        posting.refresh_from_db()
        self.assertEqual(prepared_again["status"], PayrollCycle.Status.PAYMENT_PENDING)
        self.assertIsNotNone(posting.payment_treasury_transaction_id)
        self.assertNotEqual(
            posting.payment_treasury_transaction.document_number,
            document.document_number,
        )


class EmployeeBusinessTripWorkflowTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-BIZ-TRIP", name_ar="شركة اختبار المأموريات",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="HQ", name_ar="الرئيسي", is_head_office=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="TRIP-EMP", full_name_ar="موظف مأموريات",
            branch=self.branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("10000"), currency=self.currency,
        )
        self.creator = User.objects.create_user(username="trip_creator", password="test-password")
        self.approver = User.objects.create_user(username="trip_approver", password="test-password")
        self.accountant = User.objects.create_user(username="trip_accountant", password="test-password")
        for user, role in (
            (self.creator, "admin"), (self.approver, "admin"), (self.accountant, "accountant"),
        ):
            CompanyMembership.objects.create(
                user=user, company=self.company, role=role, all_branches=True,
            )
        self.fiscal_year = FiscalYear.objects.create(
            company=self.company, name="2026",
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        cash_ledger = ChartOfAccount.objects.create(
            company=self.company, code="1100", name_ar="الخزينة", nature="asset",
        )
        self.treasury_account = TreasuryAccount.objects.create(
            company=self.company, branch=self.branch, account=cash_ledger,
            kind=TreasuryAccount.Kind.CASH, code="CASH-TRIP", name_ar="خزينة المأموريات",
        )
        self.receivable_account = ChartOfAccount.objects.create(
            company=self.company, code="1190", name_ar="عهد وسلف المأموريات", nature="asset",
        )
        self.expense_account = ChartOfAccount.objects.create(
            company=self.company, code="5300", name_ar="مصروفات انتقال ومأموريات", nature="expense",
        )
        self.payable_account = ChartOfAccount.objects.create(
            company=self.company, code="2190", name_ar="مستحقات موظفين", nature="liability",
        )
        self.client = APIClient()

    def _create_trip(self):
        self.client.force_authenticate(user=self.creator)
        return self.client.post("/api/hr/business-trips/", {
            "employee": self.employee.pk,
            "destination": "الإسكندرية",
            "purpose": "زيارة عميل ومراجعة موقع",
            "start_date": "2026-12-10",
            "end_date": "2026-12-12",
            "currency": self.currency.pk,
            "exchange_rate": "1",
            "per_diem_rate": "500",
            "per_diem_days": "3",
            "expected_expenses": "700",
            "advance_amount": "1000",
        }, format="json")

    def test_trip_approval_and_settlement_workflow(self):
        created = self._create_trip()
        self.assertEqual(created.status_code, 201, created.data)
        trip_id = created.data["id"]
        EmployeeBusinessTrip.objects.get(pk=trip_id).full_clean()
        self.assertEqual(created.data["status"], EmployeeBusinessTrip.Status.PENDING)
        self.assertEqual(created.data["expected_total"], "2200.0000")

        self.client.force_authenticate(user=self.approver)
        approved = self.client.post(
            f"/api/hr/business-trips/{trip_id}/approve/", {}, format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.data["status"], EmployeeBusinessTrip.Status.APPROVED)

        blocked_settlement = self.client.post(
            f"/api/hr/business-trips/{trip_id}/settle/",
            {"actual_expenses": "850", "settlement_date": "2026-12-13"},
            format="json",
        )
        self.assertEqual(blocked_settlement.status_code, 400, blocked_settlement.data)
        self.assertIn("صرف السلفة", str(blocked_settlement.data))

        prepared = self.client.post(
            f"/api/hr/business-trips/{trip_id}/prepare-advance/",
            {
                "treasury_account_id": self.treasury_account.pk,
                "receivable_account_id": self.receivable_account.pk,
                "transaction_date": "2026-12-09",
            },
            format="json",
        )
        self.assertEqual(prepared.status_code, 201, prepared.data)
        self.assertEqual(prepared.data["advance_transaction_status"], TreasuryTransaction.Status.DRAFT)

        def mark_advance_posted(document_id, actor):
            document = TreasuryTransaction.objects.get(pk=document_id)
            document.status = TreasuryTransaction.Status.POSTED
            document.save(update_fields=("status",))
            return document

        with patch("hr.api.post_treasury_transaction", side_effect=mark_advance_posted):
            posted = self.client.post(
                f"/api/hr/business-trips/{trip_id}/post-advance/", {}, format="json",
            )
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(posted.data["advance_transaction_status"], TreasuryTransaction.Status.POSTED)

        self.client.force_authenticate(user=self.accountant)
        with patch(
            "accounting.services.post_journal",
            side_effect=lambda entry_id, actor=None: JournalEntry.objects.get(pk=entry_id),
        ):
            settled = self.client.post(
                f"/api/hr/business-trips/{trip_id}/settle/",
                {
                    "actual_expenses": "850",
                    "settlement_date": "2026-12-13",
                    "settlement_note": "إرفاق إيصالات المصروفات",
                    "expense_account_id": self.expense_account.pk,
                    "payable_account_id": self.payable_account.pk,
                    "settlement_treasury_account_id": self.treasury_account.pk,
                },
                format="json",
            )
        self.assertEqual(settled.status_code, 200, settled.data)
        self.assertEqual(settled.data["status"], EmployeeBusinessTrip.Status.SETTLED)
        self.assertEqual(settled.data["settlement_difference"], "150.0000")
        self.assertEqual(settled.data["settlement_journal_number"], f"TRIPSET-{trip_id}")
        self.assertEqual(settled.data["settlement_cash_transaction_status"], TreasuryTransaction.Status.DRAFT)

        def mark_refund_posted(document_id, actor):
            document = TreasuryTransaction.objects.get(pk=document_id)
            self.assertEqual(document.kind, TreasuryTransaction.Kind.RECEIPT)
            self.assertEqual(document.amount, Decimal("150.0000"))
            document.status = TreasuryTransaction.Status.POSTED
            document.save(update_fields=("status",))
            return document

        with patch("hr.api.post_treasury_transaction", side_effect=mark_refund_posted):
            cash_posted = self.client.post(
                f"/api/hr/business-trips/{trip_id}/post-settlement-cash/", {}, format="json",
            )
        self.assertEqual(cash_posted.status_code, 200, cash_posted.data)
        self.assertEqual(cash_posted.data["settlement_cash_transaction_status"], TreasuryTransaction.Status.POSTED)

        repeated = self.client.post(
            f"/api/hr/business-trips/{trip_id}/settle/",
            {"actual_expenses": "850", "settlement_date": "2026-12-13"},
            format="json",
        )
        self.assertEqual(repeated.status_code, 400, repeated.data)

    def test_trip_creator_cannot_approve_own_request(self):
        created = self._create_trip()
        self.assertEqual(created.status_code, 201, created.data)
        result = self.client.post(
            f"/api/hr/business-trips/{created.data['id']}/approve/", {}, format="json",
        )
        self.assertEqual(result.status_code, 403, result.data)

    def test_trip_dates_and_amounts_are_validated(self):
        self.client.force_authenticate(user=self.creator)
        payload = {
            "employee": self.employee.pk, "destination": "القاهرة",
            "purpose": "اجتماع", "start_date": "2026-12-12",
            "end_date": "2026-12-10", "currency": self.currency.pk,
            "exchange_rate": "0", "per_diem_rate": "-1",
            "per_diem_days": "2", "expected_expenses": "0", "advance_amount": "0",
        }
        result = self.client.post("/api/hr/business-trips/", payload, format="json")
        self.assertEqual(result.status_code, 400, result.data)

    def test_foreign_currency_trip_requires_exact_approved_company_exchange_rate(self):
        sar = Currency.objects.get_or_create(code="SAR", defaults={"name_ar": "ريال سعودي"})[0]
        ExchangeRate.objects.create(
            company=self.company, currency=sar,
            rate_date=date(2026, 12, 1), rate=Decimal("13.5000000000"),
        )
        self.client.force_authenticate(user=self.creator)
        payload = {
            "employee": self.employee.pk, "destination": "الرياض",
            "purpose": "اجتماع عمل", "start_date": "2026-12-10",
            "end_date": "2026-12-12", "currency": sar.pk,
            "exchange_rate": "13.5", "exchange_rate_date": "2026-12-01",
            "per_diem_rate": "100", "per_diem_days": "2",
            "expected_expenses": "300", "advance_amount": "0",
        }
        valid = self.client.post("/api/hr/business-trips/", payload, format="json")
        self.assertEqual(valid.status_code, 201, valid.data)
        payload["exchange_rate"] = "14"
        invalid = self.client.post("/api/hr/business-trips/", payload, format="json")
        self.assertEqual(invalid.status_code, 400, invalid.data)
        self.assertIn("exchange_rate", invalid.data)

    def test_viewer_cannot_read_business_trips(self):
        viewer = User.objects.create_user(username="trip_viewer", password="test-password")
        CompanyMembership.objects.create(
            user=viewer, company=self.company, role="viewer", all_branches=True,
        )
        self._create_trip()
        self.client.force_authenticate(user=viewer)
        result = self.client.get("/api/hr/business-trips/")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(result.data), 0)



    def test_trip_expense_overrun_creates_employee_payable_and_payment_draft(self):
        created = self._create_trip()
        self.assertEqual(created.status_code, 201, created.data)
        trip_id = created.data["id"]
        self.client.force_authenticate(user=self.approver)
        approved = self.client.post(
            f"/api/hr/business-trips/{trip_id}/approve/", {}, format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        prepared = self.client.post(
            f"/api/hr/business-trips/{trip_id}/prepare-advance/",
            {
                "treasury_account_id": self.treasury_account.pk,
                "receivable_account_id": self.receivable_account.pk,
                "transaction_date": "2026-12-09",
            },
            format="json",
        )
        self.assertEqual(prepared.status_code, 201, prepared.data)

        def mark_advance_posted(document_id, actor):
            document = TreasuryTransaction.objects.get(pk=document_id)
            document.status = TreasuryTransaction.Status.POSTED
            document.save(update_fields=("status",))
            return document

        with patch("hr.api.post_treasury_transaction", side_effect=mark_advance_posted):
            posted = self.client.post(
                f"/api/hr/business-trips/{trip_id}/post-advance/", {}, format="json",
            )
        self.assertEqual(posted.status_code, 200, posted.data)

        self.client.force_authenticate(user=self.accountant)
        with patch(
            "accounting.services.post_journal",
            side_effect=lambda entry_id, actor=None: JournalEntry.objects.get(pk=entry_id),
        ):
            settled = self.client.post(
                f"/api/hr/business-trips/{trip_id}/settle/",
                {
                    "actual_expenses": "1200",
                    "settlement_date": "2026-12-13",
                    "expense_account_id": self.expense_account.pk,
                    "payable_account_id": self.payable_account.pk,
                    "settlement_treasury_account_id": self.treasury_account.pk,
                },
                format="json",
            )
        self.assertEqual(settled.status_code, 200, settled.data)
        self.assertEqual(settled.data["settlement_cash_transaction_kind"], TreasuryTransaction.Kind.PAYMENT)
        self.assertEqual(settled.data["settlement_cash_transaction_status"], TreasuryTransaction.Status.DRAFT)
        payment = TreasuryTransaction.objects.get(pk=settled.data["settlement_cash_transaction_id"])
        self.assertEqual(payment.amount, Decimal("200.0000"))
        entry = JournalEntry.objects.get(pk=settled.data["settlement_journal_entry"])
        payable_line = entry.lines.get(account=self.payable_account)
        self.assertEqual(payable_line.credit, Decimal("200.0000"))


class LeaveRequestValidationTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-LEAVE-VALID", name_ar="شركة اختبار الإجازات",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="HQ", name_ar="الرئيسي", is_head_office=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="LEAVE-001", full_name_ar="موظف إجازات",
            branch=self.branch, hire_date=date(2026, 1, 10),
            basic_salary=Decimal("8000"), currency=self.currency,
        )

    def _serializer(self, **overrides):
        payload = {
            "employee": self.employee.pk,
            "kind": LeaveRequest.Kind.ANNUAL,
            "start_date": "2026-02-10",
            "end_date": "2026-02-12",
            "days": "2",
            "reason": "إجازة سنوية",
        }
        payload.update(overrides)
        return LeaveRequestSerializer(data=payload)

    def test_rejects_reversed_dates_zero_days_and_more_days_than_period(self):
        reversed_dates = self._serializer(start_date="2026-02-12", end_date="2026-02-10")
        self.assertFalse(reversed_dates.is_valid())
        self.assertIn("end_date", reversed_dates.errors)

        zero_days = self._serializer(days="0")
        self.assertFalse(zero_days.is_valid())
        self.assertIn("days", zero_days.errors)

        too_many_days = self._serializer(start_date="2026-02-10", end_date="2026-02-11", days="3")
        self.assertFalse(too_many_days.is_valid())
        self.assertIn("days", too_many_days.errors)

    def test_rejects_overlapping_pending_or_approved_leave(self):
        LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 2, 11), end_date=date(2026, 2, 13),
            days=Decimal("3"), status=LeaveRequest.Status.PENDING,
        )
        serializer = self._serializer()
        self.assertFalse(serializer.is_valid())
        self.assertIn("start_date", serializer.errors)

    def test_rejects_annual_leave_crossing_year_and_leave_before_hire(self):
        crossing_year = self._serializer(
            start_date="2026-12-30", end_date="2027-01-02",
        )
        self.assertFalse(crossing_year.is_valid())
        self.assertIn("end_date", crossing_year.errors)

        before_hire = self._serializer(
            start_date="2026-01-01", end_date="2026-01-02",
        )
        self.assertFalse(before_hire.is_valid())
        self.assertIn("start_date", before_hire.errors)

    def test_allows_non_overlapping_valid_leave(self):
        serializer = self._serializer()
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_concurrent_overlapping_pending_leaves_cannot_both_be_approved(self):
        creator = User.objects.create_user(username="leave_creator", password="test-password")
        approver = User.objects.create_user(username="leave_approver", password="test-password")
        for user in (creator, approver):
            CompanyMembership.objects.create(
                user=user, company=self.company, role="admin", all_branches=True,
            )
        first = LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 3, 1), end_date=date(2026, 3, 3),
            days=Decimal("3"), created_by=creator,
        )
        second = LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 3, 2), end_date=date(2026, 3, 4),
            days=Decimal("3"), created_by=creator,
        )
        client = APIClient()
        client.force_authenticate(user=approver)
        first_approval = client.post(f"/api/hr/leave-requests/{first.pk}/approve/", {}, format="json")
        self.assertEqual(first_approval.status_code, 200, first_approval.data)
        second_approval = client.post(f"/api/hr/leave-requests/{second.pk}/approve/", {}, format="json")
        self.assertEqual(second_approval.status_code, 400, second_approval.data)



class HRSensitiveRecordAccessTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-SCOPE-SECURITY", name_ar="شركة اختبار صلاحيات الموارد البشرية",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="HQ", name_ar="المركز الرئيسي", is_head_office=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="HR-SEC-001", full_name_ar="موظف سري",
            branch=self.branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("10000"), currency=self.currency,
        )
        AttendanceRecord.objects.create(
            employee=self.employee, work_date=date(2026, 1, 2),
            status=AttendanceRecord.Status.PRESENT,
        )
        LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 2, 1), end_date=date(2026, 2, 1),
            days=Decimal("1"), reason="اختبار صلاحيات",
        )
        self.leave_balance = EmployeeLeaveBalance.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL, year=2026,
            opening_days=Decimal("10"), accrued_days=Decimal("20"),
            carryover_days=Decimal("2"), adjustment_days=Decimal("-1"),
        )
        self.disciplinary_action = EmployeeDisciplinaryAction.objects.create(
            employee=self.employee, kind=EmployeeDisciplinaryAction.Kind.WRITTEN_WARNING,
            incident_date=date(2026, 1, 3), reason="اختبار جزاء",
        )
        self.component = PayrollComponent.objects.create(
            company=self.company, code="HR-SEC-BONUS", name_ar="حافز سري",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            default_value=Decimal("500"),
        )
        EmployeeComponent.objects.create(
            employee=self.employee, component=self.component,
            effective_from=date(2026, 1, 1), value=Decimal("500"),
        )
        EmployeeSalaryHistory.objects.create(
            employee=self.employee, effective_date=date(2026, 1, 1),
            previous_salary=Decimal("9000"), new_salary=Decimal("10000"),
            reason="اختبار صلاحيات",
        )
        self.loan = EmployeeLoan.objects.create(
            employee=self.employee, reference="HR-SEC-LOAN",
            issue_date=date(2026, 1, 1), principal=Decimal("1000"),
            installment_count=1, installment_amount=Decimal("1000"),
            outstanding_balance=Decimal("1000"), status=EmployeeLoan.Status.ACTIVE,
        )
        LoanInstallment.objects.create(
            loan=self.loan, due_date=date(2026, 2, 1), amount=Decimal("1000"),
        )
        self.viewer = User.objects.create_user(
            username="hr_scope_viewer", password="test-password",
        )
        CompanyMembership.objects.create(
            user=self.viewer, company=self.company, role="viewer", all_branches=True,
        )
        self.accountant = User.objects.create_user(
            username="hr_scope_accountant", password="test-password",
        )
        CompanyMembership.objects.create(
            user=self.accountant, company=self.company, role="accountant", all_branches=True,
        )
        self.client = APIClient()

    def test_viewer_cannot_read_employee_pay_components_or_loan_installments(self):
        self.client.force_authenticate(user=self.viewer)
        endpoints = (
            "/api/hr/employee-components/",
            "/api/hr/attendance/",
            "/api/hr/leave-requests/",
            "/api/hr/leave-balances/",
            "/api/hr/employee-loans/",
            "/api/hr/salary-history/",
            "/api/hr/loan-installments/",
            "/api/hr/disciplinary-actions/",
            "/api/hr/disciplinary-actions/",
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                result = self.client.get(endpoint)
                self.assertEqual(result.status_code, 200, result.data)
                self.assertEqual(len(result.data), 0)

    def test_accountant_with_company_branch_access_can_read_hr_records(self):
        self.client.force_authenticate(user=self.accountant)
        endpoints = (
            "/api/hr/employee-components/",
            "/api/hr/attendance/",
            "/api/hr/leave-requests/",
            "/api/hr/employee-loans/",
            "/api/hr/salary-history/",
            "/api/hr/loan-installments/",
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                result = self.client.get(endpoint)
                self.assertEqual(result.status_code, 200, result.data)
                self.assertEqual(len(result.data), 1)

    def test_accountant_cannot_create_disciplinary_actions_without_admin_role(self):
        self.client.force_authenticate(user=self.accountant)
        result = self.client.post("/api/hr/disciplinary-actions/", {
            "employee": self.employee.pk,
            "kind": "written_warning",
            "incident_date": "2026-01-04",
            "reason": "محاولة إنشاء بدون صلاحية مدير",
        }, format="json")
        self.assertEqual(result.status_code, 403, result.data)

    def test_disciplinary_action_cannot_be_approved_by_its_creator(self):
        admin = User.objects.create_user(username="hr_discipline_admin", password="test-password")
        CompanyMembership.objects.create(
            user=admin, company=self.company, role="admin", all_branches=True,
        )
        self.client.force_authenticate(user=admin)
        created = self.client.post("/api/hr/disciplinary-actions/", {
            "employee": self.employee.pk,
            "kind": "deduction",
            "incident_date": "2026-01-05",
            "deduction_amount": "250.00",
            "reason": "خصم تجريبي",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        decision = self.client.post(
            f"/api/hr/disciplinary-actions/{created.data['id']}/approve/", {}, format="json",
        )
        self.assertEqual(decision.status_code, 403, decision.data)


    def test_leave_balance_calculates_used_and_available_days_from_approved_requests(self):
        LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 2, 10), end_date=date(2026, 2, 11),
            days=Decimal("1.5"), status=LeaveRequest.Status.APPROVED,
            reason="إجازة معتمدة للاختبار",
        )
        self.leave_balance.refresh_from_db()
        self.assertEqual(self.leave_balance.used_days, Decimal("1.5"))
        self.assertEqual(self.leave_balance.available_days, Decimal("29.5"))

    def test_leave_balance_endpoint_is_visible_to_company_accountant(self):
        self.client.force_authenticate(user=self.accountant)
        result = self.client.get("/api/hr/leave-balances/")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(result.data), 1)
        self.assertEqual(result.data[0]["available_days"], "31.00")


class PayrollEmploymentEligibilityTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-EMPLOYMENT-GUARD", name_ar="شركة اختبار استحقاق المرتبات",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )

    def employee(self, code, **overrides):
        values = {
            "company": self.company, "code": code, "full_name_ar": code,
            "branch": self.branch, "hire_date": date(2025, 1, 1),
            "basic_salary": Decimal("10000"), "currency": self.currency,
        }
        values.update(overrides)
        return Employee.objects.create(**values)

    def cycle(self, month):
        start = date(month.year, month.month, 1)
        end = (start.replace(day=28) + __import__("datetime").timedelta(days=4)).replace(day=1) - __import__("datetime").timedelta(days=1)
        return PayrollCycle.objects.create(
            company=self.company, period_start=start, period_end=end,
            payment_date=end,
        )

    def test_unpaid_leave_pauses_all_deductions_and_statutory_components(self):
        employee = self.employee(
            "EMP-UNPAID-GUARD",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.UNPAID_LEAVE,
        )
        LeaveRequest.objects.create(
            employee=employee, kind=LeaveRequest.Kind.UNPAID,
            start_date=date(2026, 1, 1), end_date=date(2026, 1, 31),
            days=Decimal("31"), reason="إجازة بدون راتب",
            status=LeaveRequest.Status.APPROVED,
        )
        cycle = self.cycle(date(2026, 1, 1))
        components = [
            ("ALLOW", PayrollComponent.Kind.EARNING, PayrollComponent.Method.FIXED, False),
            ("ALLOW-OK", PayrollComponent.Kind.EARNING, PayrollComponent.Method.FIXED, True),
            ("DEDUCT", PayrollComponent.Kind.DEDUCTION, PayrollComponent.Method.FIXED, True),
            ("INS", PayrollComponent.Kind.DEDUCTION, PayrollComponent.Method.EMPLOYEE_INSURANCE, True),
            ("ER-INS", PayrollComponent.Kind.EMPLOYER_SHARE, PayrollComponent.Method.EMPLOYER_INSURANCE, True),
        ]
        for code, kind, method, allowed in components:
            component = PayrollComponent.objects.create(
                company=self.company, code=code, name_ar=code,
                kind=kind, method=method, pay_during_unpaid_leave=allowed,
            )
            EmployeeComponent.objects.create(
                employee=employee, component=component,
                value=Decimal("100"), effective_from=date(2026, 1, 1),
            )

        calculate_payroll_cycle(cycle.pk)
        result = cycle.results.get(employee=employee)

        self.assertEqual(result.basic_salary_snapshot, Decimal("10000.0000"))
        self.assertEqual(result.earnings_total, Decimal("100.00"))
        self.assertEqual(result.employee_deductions_total, Decimal("0.00"))
        self.assertEqual(result.employer_share_total, Decimal("0.00"))
        self.assertTrue(result.lines.filter(code_snapshot="ALLOW-OK").exists())
        self.assertFalse(result.lines.filter(code_snapshot__in=("ALLOW", "DEDUCT", "INS", "ER-INS")).exists())

    def test_unpaid_leave_ends_on_approved_return_date_and_payroll_resumes_next_cycle(self):
        employee = self.employee(
            "EMP-UNPAID-RETURN",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.UNPAID_LEAVE,
        )
        LeaveRequest.objects.create(
            employee=employee, kind=LeaveRequest.Kind.UNPAID,
            start_date=date(2026, 1, 1), end_date=date(2026, 1, 31),
            days=Decimal("31"), reason="إجازة بدون راتب",
            status=LeaveRequest.Status.APPROVED,
        )
        january = self.cycle(date(2026, 1, 1))
        february = self.cycle(date(2026, 2, 1))

        calculate_payroll_cycle(january.pk)
        calculate_payroll_cycle(february.pk)

        self.assertEqual(january.results.get(employee=employee).net_pay, Decimal("0.00"))
        self.assertEqual(february.results.get(employee=employee).net_pay, Decimal("10000.00"))

    def test_resigned_and_retired_employees_stop_after_their_service_end_even_if_status_fields_conflict(self):
        resigned = self.employee(
            "EMP-RESIGNED-MISMATCH",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.RESIGNED,
            termination_date=date(2026, 1, 15),
        )
        retired = self.employee(
            "EMP-RETIRED-MISMATCH",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.RETIRED,
            pension_date=date(2026, 1, 15),
        )
        date_only_exit = self.employee(
            "EMP-EXIT-DATE-ONLY",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.PERMANENT,
            termination_date=date(2026, 1, 15),
        )
        january = self.cycle(date(2026, 1, 1))
        february = self.cycle(date(2026, 2, 1))

        calculate_payroll_cycle(january.pk)
        calculate_payroll_cycle(february.pk)

        self.assertEqual(january.results.count(), 3)
        self.assertEqual(january.results.get(employee=resigned).net_pay, Decimal("5000.00"))
        self.assertEqual(january.results.get(employee=retired).net_pay, Decimal("5000.00"))
        self.assertEqual(january.results.get(employee=date_only_exit).net_pay, Decimal("5000.00"))
        self.assertFalse(february.results.filter(employee__in=(resigned, retired, date_only_exit)).exists())
        self.assertTrue(Employee.objects.filter(pk__in=(resigned.pk, retired.pk, date_only_exit.pk)).exists())


class SalaryIncreaseDecisionServiceTests(TestCase):
    def setUp(self):
        from hr.models import SalaryIncreaseDecision
        self.Decision = SalaryIncreaseDecision
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-SALARY-DECISION", name_ar="شركة اختبار قرارات الزيادة",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="EMP-RAISE", full_name_ar="موظف الزيادة",
            branch=self.branch, hire_date=date(2025, 1, 1),
            basic_salary=Decimal("10000"), currency=self.currency,
        )

    def next_month(self, value):
        return (value.replace(day=28) + __import__("datetime").timedelta(days=4)).replace(day=1)

    def decision(self, number, effective_month, value="10", method="percentage"):
        return self.Decision.objects.create(
            company=self.company, number=number, issued_on=date.today(),
            effective_month=effective_month, method=method, value=Decimal(value),
            scope=self.Decision.Scope.ALL, reason="زيادة دورية معتمدة",
        )

    def test_percentage_increases_compound_and_future_salary_history_does_not_rewrite_current_salary(self):
        from hr.salary_increase_services import (
            approve_salary_increase, apply_salary_increase, preview_salary_increase,
        )
        current_month = date.today().replace(day=1)
        first = self.decision("RAISE-001", current_month, "10", "percentage")

        preview = preview_salary_increase(first)
        self.assertEqual(preview["employees"][0]["previous_salary"], "10000.0000")
        self.assertEqual(preview["employees"][0]["new_salary"], "11000.00")
        approve_salary_increase(first.pk, None)
        self.assertEqual(first.lines.count(), 1)
        self.assertIsNone(first.lines.get().salary_history_id)
        apply_salary_increase(first.pk, None)
        self.assertIsNotNone(first.lines.get().salary_history_id)
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.basic_salary, Decimal("11000.00"))

        future_month = self.next_month(current_month)
        second = self.decision("RAISE-002", future_month, "10", "percentage")
        second_preview = preview_salary_increase(second)
        self.assertEqual(second_preview["employees"][0]["previous_salary"], "11000.0000")
        self.assertEqual(second_preview["employees"][0]["new_salary"], "12100.00")
        approve_salary_increase(second.pk, None)
        apply_salary_increase(second.pk, None)

        self.employee.refresh_from_db()
        self.assertEqual(self.employee.basic_salary, Decimal("11000.00"))
        self.assertEqual(salary_for_date(self.employee, future_month), Decimal("12100.00"))
        self.assertEqual(EmployeeSalaryHistory.objects.filter(employee=self.employee).count(), 2)

    def test_fixed_increase_is_blocked_when_payroll_period_is_already_approved(self):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from hr.salary_increase_services import preview_salary_increase
        effective_month = date.today().replace(day=1)
        end = (effective_month.replace(day=28) + __import__("datetime").timedelta(days=4)).replace(day=1) - __import__("datetime").timedelta(days=1)
        PayrollCycle.objects.create(
            company=self.company, period_start=effective_month, period_end=end,
            payment_date=end, status=PayrollCycle.Status.APPROVED,
        )
        decision = self.decision("RAISE-003", effective_month, "500", "fixed")

        with self.assertRaises(DjangoValidationError):
            preview_salary_increase(decision)
        self.assertFalse(EmployeeSalaryHistory.objects.filter(employee=self.employee).exists())


    def test_apply_rejects_employee_scope_changes_after_approval(self):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from hr.salary_increase_services import approve_salary_increase, apply_salary_increase
        decision = self.decision("RAISE-004", date.today().replace(day=1))
        approve_salary_increase(decision.pk, None)
        self.employee.status = Employee.Status.RESIGNED
        self.employee.termination_date = date.today()
        self.employee.save(update_fields=("status", "termination_date", "updated_at"))

        with self.assertRaises(DjangoValidationError):
            apply_salary_increase(decision.pk, None)
        decision.refresh_from_db()
        self.assertEqual(decision.status, self.Decision.Status.APPROVED)
        self.assertFalse(EmployeeSalaryHistory.objects.filter(employee=self.employee).exists())


    def test_creator_cannot_approve_own_salary_increase_decision(self):
        from django.core.exceptions import PermissionDenied
        from hr.salary_increase_services import approve_salary_increase

        creator = User.objects.create_user(username="salary_raise_creator", password="test-password")
        approver = User.objects.create_user(username="salary_raise_approver", password="test-password")
        decision = self.decision("RAISE-MAKER-CHECKER-001", date.today().replace(day=1))
        decision.created_by = creator
        decision.save(update_fields=("created_by", "updated_at"))

        with self.assertRaises(PermissionDenied):
            approve_salary_increase(decision.pk, creator)

        decision.refresh_from_db()
        self.assertEqual(decision.status, self.Decision.Status.DRAFT)
        self.assertFalse(decision.lines.exists())

        approve_salary_increase(decision.pk, approver)
        decision.refresh_from_db()
        self.assertEqual(decision.status, self.Decision.Status.APPROVED)
        self.assertEqual(decision.approved_by_id, approver.pk)

    def test_second_approved_salary_increase_for_same_employee_month_is_blocked(self):
        from hr.salary_increase_services import approve_salary_increase, preview_salary_increase

        effective_month = date.today().replace(day=1)
        first = self.decision("RAISE-OVERLAP-001", effective_month, "5", "percentage")
        approve_salary_increase(first.pk, None)

        second = self.decision("RAISE-OVERLAP-002", effective_month, "7", "percentage")
        with self.assertRaises(ValidationError):
            preview_salary_increase(second)

        first.refresh_from_db()
        self.assertEqual(first.status, self.Decision.Status.APPROVED)
        self.assertFalse(second.lines.exists())

    def test_fixed_amount_increase_is_previewed_and_applied_to_salary_history(self):
        from hr.salary_increase_services import (
            approve_salary_increase, apply_salary_increase, preview_salary_increase,
        )
        effective_month = date.today().replace(day=1)
        decision = self.decision("RAISE-FIXED-001", effective_month, "750", "fixed")

        preview = preview_salary_increase(decision)
        self.assertEqual(preview["employees"][0]["previous_salary"], "10000.0000")
        self.assertEqual(preview["employees"][0]["increase_amount"], "750.00")
        self.assertEqual(preview["employees"][0]["new_salary"], "10750.00")

        approve_salary_increase(decision.pk, None)
        result = apply_salary_increase(decision.pk, None)

        self.employee.refresh_from_db()
        self.assertEqual(self.employee.basic_salary, Decimal("10750.00"))
        self.assertEqual(result["applied_count"], 1)
        self.assertEqual(salary_for_date(self.employee, effective_month), Decimal("10750.00"))

    def test_selected_scope_and_employee_exclusions_are_respected(self):
        from hr.salary_increase_services import preview_salary_increase

        other = Employee.objects.create(
            company=self.company, code="EMP-RAISE-OTHER",
            full_name_ar="موظف آخر", branch=self.branch,
            hire_date=date(2025, 1, 1), basic_salary=Decimal("8000"),
            currency=self.currency,
        )
        decision = self.decision(
            "RAISE-SELECTED-001", date.today().replace(day=1), "5", "percentage",
        )
        decision.scope = self.Decision.Scope.SELECTED
        decision.employee_ids = [self.employee.pk, other.pk]
        decision.excluded_employee_ids = [other.pk]
        decision.save()

        preview = preview_salary_increase(decision)

        self.assertEqual(preview["employee_count"], 1)
        self.assertEqual(
            [row["employee_id"] for row in preview["employees"]],
            [self.employee.pk],
        )
        self.assertEqual(preview["employees"][0]["new_salary"], "10500.00")

    def test_percent_basic_component_tracks_future_increase_while_fixed_component_stays_fixed(self):
        from hr.salary_increase_services import approve_salary_increase, apply_salary_increase

        effective_month = self.next_month(date.today().replace(day=1))
        decision = self.decision(
            "RAISE-COMPONENT-001", effective_month, "10", "percentage",
        )
        approve_salary_increase(decision.pk, None)
        apply_salary_increase(decision.pk, None)

        percentage_component = PayrollComponent.objects.create(
            company=self.company, code="RAISE-PERCENT",
            name_ar="بدل نسبة من الأساسي", kind=PayrollComponent.Kind.EARNING,
            method=PayrollComponent.Method.PERCENT_BASIC,
        )
        fixed_component = PayrollComponent.objects.create(
            company=self.company, code="RAISE-FIXED",
            name_ar="بدل ثابت", kind=PayrollComponent.Kind.EARNING,
            method=PayrollComponent.Method.FIXED,
        )
        EmployeeComponent.objects.create(
            employee=self.employee, component=percentage_component,
            value=Decimal("10"), effective_from=effective_month,
        )
        EmployeeComponent.objects.create(
            employee=self.employee, component=fixed_component,
            value=Decimal("500"), effective_from=effective_month,
        )
        period_end = (
            effective_month.replace(day=28) + __import__("datetime").timedelta(days=4)
        ).replace(day=1) - __import__("datetime").timedelta(days=1)
        cycle = PayrollCycle.objects.create(
            company=self.company, period_start=effective_month,
            period_end=period_end, payment_date=period_end,
        )

        calculate_payroll_cycle(cycle.pk)

        result = cycle.results.get(employee=self.employee)
        self.assertEqual(result.lines.get(code_snapshot="BASIC").amount, Decimal("11000.00"))
        self.assertEqual(
            result.lines.get(code_snapshot="RAISE-PERCENT").amount,
            Decimal("1100.00"),
        )
        self.assertEqual(
            result.lines.get(code_snapshot="RAISE-FIXED").amount,
            Decimal("500.00"),
        )

    def test_partial_unpaid_leave_prorates_basic_and_fixed_allowances(self):
        employee = Employee.objects.create(
            company=self.company, code="EMP-UNPAID-PARTIAL",
            full_name_ar="موظف إجازة جزئية", branch=self.branch,
            hire_date=date(2025, 1, 1), basic_salary=Decimal("10000"),
            currency=self.currency,
        )
        LeaveRequest.objects.create(
            employee=employee, kind=LeaveRequest.Kind.UNPAID,
            start_date=date(2026, 1, 16), end_date=date(2026, 1, 30),
            days=Decimal("15"), reason="إجازة بدون راتب جزئية",
            status=LeaveRequest.Status.APPROVED,
        )
        cycle = PayrollCycle.objects.create(
            company=self.company, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 1, 31),
        )
        regular_allowance = PayrollComponent.objects.create(
            company=self.company, code="PART-REG", name_ar="بدل يتناسب مع أيام العمل",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
        )
        continuing_allowance = PayrollComponent.objects.create(
            company=self.company, code="PART-CONT", name_ar="بدل يستمر أثناء الإجازة",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
            pay_during_unpaid_leave=True,
        )
        EmployeeComponent.objects.create(
            employee=employee, component=regular_allowance,
            value=Decimal("600"), effective_from=date(2026, 1, 1),
        )
        EmployeeComponent.objects.create(
            employee=employee, component=continuing_allowance,
            value=Decimal("200"), effective_from=date(2026, 1, 1),
        )

        calculate_payroll_cycle(cycle.pk)
        result = cycle.results.get(employee=employee)

        self.assertEqual(result.lines.get(code_snapshot="BASIC").amount, Decimal("5000.00"))
        self.assertEqual(result.lines.get(code_snapshot="PART-REG").amount, Decimal("300.00"))
        self.assertEqual(result.lines.get(code_snapshot="PART-CONT").amount, Decimal("200.00"))


class SalaryIncreasePerEmployeeApplicationTests(TestCase):
    """Regression coverage for applying distinct approved salaries per employee."""

    def setUp(self):
        from hr.models import SalaryIncreaseDecision
        self.Decision = SalaryIncreaseDecision
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-SALARY-ISOLATION", name_ar="شركة اختبار عزل زيادات الموظفين",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.employee_a = Employee.objects.create(
            company=self.company, code="RAISE-A", full_name_ar="موظف أ",
            branch=self.branch, hire_date=date(2025, 1, 1),
            basic_salary=Decimal("10000"), currency=self.currency,
        )
        self.employee_b = Employee.objects.create(
            company=self.company, code="RAISE-B", full_name_ar="موظف ب",
            branch=self.branch, hire_date=date(2025, 1, 1),
            basic_salary=Decimal("20000"), currency=self.currency,
        )

    def test_apply_uses_each_employee_own_approved_new_salary(self):
        from hr.salary_increase_services import (
            approve_salary_increase, apply_salary_increase,
        )
        decision = self.Decision.objects.create(
            company=self.company, number="RAISE-ISOLATION-001",
            issued_on=date.today(), effective_month=date.today().replace(day=1),
            method=self.Decision.Method.PERCENTAGE, value=Decimal("10"),
            scope=self.Decision.Scope.ALL, reason="اختبار عدم خلط رواتب الموظفين",
        )

        preview = approve_salary_increase(decision.pk, None)
        self.assertEqual(preview["employee_count"], 2)
        apply_salary_increase(decision.pk, None)

        self.employee_a.refresh_from_db()
        self.employee_b.refresh_from_db()
        self.assertEqual(self.employee_a.basic_salary, Decimal("11000.00"))
        self.assertEqual(self.employee_b.basic_salary, Decimal("22000.00"))
        self.assertEqual(
            self.employee_a.salary_history.get().new_salary, Decimal("11000.00"),
        )
        self.assertEqual(
            self.employee_b.salary_history.get().new_salary, Decimal("22000.00"),
        )


class PayrollStaticUnpaidLeaveAndExitDateTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"},
        )[0]
        self.company = Company.objects.create(
            code="HR-LEAVE-EXIT-GUARD", name_ar="شركة اختبار الإجازة ونهاية الخدمة",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )

    def employee(self, code, **overrides):
        values = {
            "company": self.company, "code": code, "full_name_ar": code,
            "branch": self.branch, "hire_date": date(2025, 1, 1),
            "basic_salary": Decimal("10000"), "currency": self.currency,
        }
        values.update(overrides)
        return Employee.objects.create(**values)

    def cycle(self):
        start = date(2026, 1, 1)
        return PayrollCycle.objects.create(
            company=self.company, period_start=start, period_end=date(2026, 1, 31),
            payment_date=date(2026, 1, 31),
        )

    def test_static_unpaid_leave_pauses_basic_allowances_and_deductions_without_leave_request(self):
        employee = self.employee(
            "EMP-STATIC-UNPAID",
            status=Employee.Status.UNPAID_LEAVE,
            employment_status=Employee.EmploymentStatus.PERMANENT,
        )
        for code, kind in (
            ("STATIC-ALLOW", PayrollComponent.Kind.EARNING),
            ("STATIC-DEDUCT", PayrollComponent.Kind.DEDUCTION),
        ):
            component = PayrollComponent.objects.create(
                company=self.company, code=code, name_ar=code,
                kind=kind, method=PayrollComponent.Method.FIXED,
            )
            EmployeeComponent.objects.create(
                employee=employee, component=component,
                value=Decimal("500"), effective_from=date(2026, 1, 1),
            )

        cycle = self.cycle()
        calculate_payroll_cycle(cycle.pk)
        result = cycle.results.get(employee=employee)

        self.assertEqual(result.net_pay, Decimal("0.00"))
        self.assertEqual(result.earnings_total, Decimal("0.00"))
        self.assertEqual(result.employee_deductions_total, Decimal("0.00"))
        self.assertFalse(result.lines.filter(code_snapshot__in=("STATIC-ALLOW", "STATIC-DEDUCT")).exists())

    def test_earliest_of_pension_and_termination_dates_ends_partial_month_pay(self):
        employee = self.employee(
            "EMP-EARLIEST-EXIT",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.RETIRED,
            termination_date=date(2026, 1, 15),
            pension_date=date(2026, 1, 25),
        )
        cycle = self.cycle()

        calculate_payroll_cycle(cycle.pk)

        result = cycle.results.get(employee=employee)
        self.assertEqual(result.net_pay, Decimal("5000.00"))


    def test_conflicting_exit_date_before_cycle_start_excludes_all_payroll_items(self):
        employee = self.employee(
            "EMP-EXIT-BEFORE-CYCLE",
            status=Employee.Status.ACTIVE,
            employment_status=Employee.EmploymentStatus.RETIRED,
            termination_date=date(2025, 12, 15),
            pension_date=date(2026, 1, 15),
        )
        allowance = PayrollComponent.objects.create(
            company=self.company, code="EXIT-FIXED", name_ar="بدل ثابت",
            kind=PayrollComponent.Kind.EARNING, method=PayrollComponent.Method.FIXED,
        )
        EmployeeComponent.objects.create(
            employee=employee, component=allowance,
            value=Decimal("500"), effective_from=date(2025, 1, 1),
        )
        cycle = self.cycle()

        calculate_payroll_cycle(cycle.pk)

        self.assertFalse(cycle.results.filter(employee=employee).exists())
