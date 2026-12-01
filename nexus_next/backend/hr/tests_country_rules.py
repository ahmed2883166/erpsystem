from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from accounts.models import User
from companies.models import Branch, Company, CompanyMembership, Currency
from hr.models import Employee, EmployeeComponent, PayrollComponent, PayrollCycle, PayrollRuleSet
from hr.serializers import PayrollComponentSerializer, PayrollRuleSetSerializer
from hr.services import calculate_payroll_cycle
from rest_framework.test import APIClient


class CountryPayrollRulesTests(TestCase):
    def setUp(self):
        self.egp = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.sar = Currency.objects.create(code="SAR", name_ar="ريال سعودي")
        self.egypt = Company.objects.create(
            code="COUNTRY-EG", name_ar="شركة مصرية", country="EG",
            activity="commercial", base_currency=self.egp,
        )
        self.saudi = Company.objects.create(
            code="COUNTRY-SA", name_ar="شركة سعودية", country="SA",
            activity="commercial", base_currency=self.sar,
        )

    def test_saudi_payroll_rule_set_rejects_salary_income_tax_configuration(self):
        serializer = PayrollRuleSetSerializer(data={
            "company": self.saudi.pk,
            "country": "SA",
            "name": "قواعد السعودية",
            "effective_from": "2026-01-01",
            "configuration": {
                "insurance": {"min_base": "0", "max_base": "100000", "employee_rate": "9", "employer_rate": "9"},
                "tax": {"annual_personal_exemption": "0", "annual_brackets": [{"up_to": None, "rate": "0"}]},
            },
            "is_active": True,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("configuration", serializer.errors)

    def test_saudi_payroll_component_rejects_progressive_salary_tax(self):
        serializer = PayrollComponentSerializer(data={
            "company": self.saudi.pk,
            "code": "SA-SALARY-TAX",
            "name_ar": "ضريبة دخل المرتبات",
            "kind": PayrollComponent.Kind.DEDUCTION,
            "method": PayrollComponent.Method.PROGRESSIVE_TAX,
            "default_value": "0",
            "affects_taxable_base": False,
            "affects_insurance_base": False,
            "requires_approval": False,
            "is_active": True,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("method", serializer.errors)

    def test_egypt_payroll_rule_set_accepts_progressive_tax_configuration(self):
        serializer = PayrollRuleSetSerializer(data={
            "company": self.egypt.pk,
            "country": "EG",
            "name": "قواعد مصر",
            "effective_from": "2026-01-01",
            "configuration": {
                "insurance": {"min_base": "2700", "max_base": "16700", "employee_rate": "11", "employer_rate": "18.75"},
                "tax": {"annual_personal_exemption": "20000", "annual_brackets": [
                    {"up_to": "40000", "rate": "0"}, {"up_to": None, "rate": "27.5"},
                ]},
            },
            "is_active": True,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_rule_set_cannot_be_changed_after_a_payroll_cycle_references_it(self):
        rule_set = PayrollRuleSet.objects.create(
            company=self.egypt, country="EG", name="قواعد مصر 2026",
            effective_from=date(2026, 1, 1),
            configuration={"monthly_daily_divisor": "30"},
        )
        PayrollCycle.objects.create(
            company=self.egypt,
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31),
            payment_date=date(2026, 2, 1),
            rule_set=rule_set,
        )
        rule_set.configuration = {"monthly_daily_divisor": "26"}
        with self.assertRaises(ValidationError):
            rule_set.save()

    def test_new_payroll_rule_version_closes_the_previous_effective_period(self):
        admin = User.objects.create_user(username="rules-admin", password="test-password")
        CompanyMembership.objects.create(user=admin, company=self.egypt, role="admin", all_branches=True)
        old = PayrollRuleSet.objects.create(
            company=self.egypt, country="EG", name="قواعد قديمة",
            effective_from=date(2026, 1, 1), configuration={"monthly_daily_divisor": "30"},
        )
        client = APIClient()
        client.force_authenticate(admin)
        response = client.post("/api/hr/payroll-rule-sets/", {
            "company": self.egypt.pk, "country": "EG", "name": "قواعد جديدة",
            "effective_from": "2027-01-01", "configuration": {"monthly_daily_divisor": "30"},
            "is_active": True,
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        old.refresh_from_db()
        self.assertEqual(old.effective_to, date(2026, 12, 31))

    def test_open_payroll_rule_version_can_roll_forward(self):
        PayrollRuleSet.objects.create(
            company=self.egypt, country="EG", name="قواعد أولى",
            effective_from=date(2026, 1, 1),
            configuration={"monthly_daily_divisor": "30"},
        )
        serializer = PayrollRuleSetSerializer(data={
            "company": self.egypt.pk, "country": "EG", "name": "قواعد متداخلة",
            "effective_from": "2026-06-01", "effective_to": "2027-05-31",
            "configuration": {"monthly_daily_divisor": "30"}, "is_active": True,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_retirement_age_setting_accepts_only_60_or_61(self):
        for age in (60, 61):
            serializer = PayrollRuleSetSerializer(data={
                "company": self.egypt.pk, "country": "EG", "name": f"قواعد تقاعد {age}",
                "effective_from": f"202{age - 60}-01-01", "retirement_age": age,
                "configuration": {"monthly_daily_divisor": "30"}, "is_active": True,
            })
            self.assertTrue(serializer.is_valid(), serializer.errors)
        invalid = PayrollRuleSetSerializer(data={
            "company": self.egypt.pk, "country": "EG", "name": "سن تقاعد غير صالح",
            "effective_from": "2028-01-01", "retirement_age": 59,
            "configuration": {"monthly_daily_divisor": "30"}, "is_active": True,
        })
        self.assertFalse(invalid.is_valid())
        self.assertIn("retirement_age", invalid.errors)

    def test_retirement_age_cannot_be_changed_after_rule_set_is_used(self):
        rule_set = PayrollRuleSet.objects.create(
            company=self.egypt, country="EG", name="قواعد تقاعد محفوظة",
            effective_from=date(2026, 1, 1), retirement_age=60,
            configuration={"monthly_daily_divisor": "30"},
        )
        PayrollCycle.objects.create(
            company=self.egypt, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1), rule_set=rule_set,
        )
        rule_set.retirement_age = 61
        with self.assertRaises(ValidationError):
            rule_set.save()

    def test_saudi_payroll_calculation_rejects_legacy_progressive_tax_component(self):
        branch = Branch.objects.create(company=self.saudi, code="MAIN", name_ar="الرئيسي", is_head_office=True)
        employee = Employee.objects.create(
            company=self.saudi, code="SA-EMP", full_name_ar="موظف سعودي",
            branch=branch, hire_date=date(2026, 1, 1),
            basic_salary=Decimal("8000"), currency=self.sar,
        )
        rules = PayrollRuleSet.objects.create(
            company=self.saudi, country="SA", name="GOSI",
            effective_from=date(2026, 1, 1),
            configuration={"insurance": {"min_base": "0", "max_base": "100000", "employee_rate": "9", "employer_rate": "9"}},
        )
        cycle = PayrollCycle.objects.create(
            company=self.saudi, period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31), payment_date=date(2026, 2, 1), rule_set=rules,
        )
        tax_component = PayrollComponent.objects.create(
            company=self.saudi, code="LEGACY-TAX", name_ar="ضريبة شرائح قديمة",
            kind=PayrollComponent.Kind.DEDUCTION, method=PayrollComponent.Method.PROGRESSIVE_TAX,
        )
        EmployeeComponent.objects.create(
            employee=employee, component=tax_component, effective_from=date(2026, 1, 1),
        )
        with self.assertRaises(ValidationError):
            calculate_payroll_cycle(cycle.pk)

    def test_new_rule_version_is_rejected_when_an_old_cycle_crosses_its_start(self):
        rule_set = PayrollRuleSet.objects.create(
            company=self.egypt, country="EG", name="قواعد ممتدة",
            effective_from=date(2026, 1, 1), configuration={"monthly_daily_divisor": "30"},
        )
        PayrollCycle.objects.create(
            company=self.egypt, period_start=date(2026, 1, 1),
            period_end=date(2026, 12, 31), payment_date=date(2027, 1, 1),
            rule_set=rule_set,
        )
        serializer = PayrollRuleSetSerializer(data={
            "company": self.egypt.pk, "country": "EG", "name": "إصدار جديد",
            "effective_from": "2026-06-01", "configuration": {"monthly_daily_divisor": "30"},
            "is_active": True,
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("effective_from", serializer.errors)
