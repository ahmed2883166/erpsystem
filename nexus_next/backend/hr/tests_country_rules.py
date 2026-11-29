from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from companies.models import Company, Currency
from hr.models import PayrollComponent, PayrollCycle, PayrollRuleSet
from hr.serializers import PayrollComponentSerializer, PayrollRuleSetSerializer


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

    def test_overlapping_payroll_rule_versions_are_rejected(self):
        PayrollRuleSet.objects.create(
            company=self.egypt, country="EG", name="قواعد أولى",
            effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31),
            configuration={"monthly_daily_divisor": "30"},
        )
        serializer = PayrollRuleSetSerializer(data={
            "company": self.egypt.pk, "country": "EG", "name": "قواعد متداخلة",
            "effective_from": "2026-06-01", "effective_to": "2027-05-31",
            "configuration": {"monthly_daily_divisor": "30"}, "is_active": True,
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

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
