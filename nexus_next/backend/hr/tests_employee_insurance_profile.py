from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings

from companies.models import Branch, Company, Currency
from hr.models import Employee
from hr.serializers import EmployeeSerializer


@override_settings(
    FIELD_ENCRYPTION_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    FIELD_HASH_KEY="admrail-test-field-hash-key",
)
class EmployeeInsuranceProfileTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="HR-INSURANCE-PROFILE", name_ar="شركة اختبار التأمينات",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )

    def payload(self, **overrides):
        return {
            "company": self.company.pk,
            "code": "EMP-001",
            "full_name_ar": "موظف اختبار",
            "birth_date": "1960-01-01",
            "branch": self.branch.pk,
            "hire_date": "2026-01-01",
            "basic_salary": "10000",
            "national_id": "29901011234567",
            "insurance_number": "123456789",
            "is_insured": True,
            "insurance_wage": "8000",
            "employment_status": "permanent",
            **overrides,
        }

    def test_valid_employee_insurance_and_employment_fields_are_saved(self):
        serializer = EmployeeSerializer(data=self.payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)
        employee = serializer.save()
        self.assertTrue(employee.is_insured)
        self.assertEqual(employee.insurance_wage, Decimal("8000"))
        self.assertEqual(employee.employment_status, Employee.EmploymentStatus.PERMANENT)

    def test_national_id_must_contain_fourteen_digits(self):
        serializer = EmployeeSerializer(data=self.payload(national_id="12345"))
        self.assertFalse(serializer.is_valid())
        self.assertIn("national_id", serializer.errors)

    def test_saudi_identity_number_is_not_forced_to_egyptian_fourteen_digit_length(self):
        sar = Currency.objects.create(code="SAR", name_ar="ريال سعودي")
        saudi = Company.objects.create(
            code="HR-SA-IDENTITY", name_ar="شركة سعودية للاختبار",
            country="SA", activity="commercial", base_currency=sar,
        )
        branch = Branch.objects.create(
            company=saudi, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        serializer = EmployeeSerializer(data={
            "company": saudi.pk, "code": "SA-EMP-01", "full_name_ar": "موظف سعودي",
            "branch": branch.pk, "hire_date": "2026-01-01", "basic_salary": "8000",
            "national_id": "1234567890", "is_insured": False, "insurance_wage": "0",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_duplicate_national_id_is_rejected_within_company(self):
        Employee.objects.create(
            company=self.company, code="EMP-OLD", full_name_ar="موظف سابق",
            branch=self.branch, hire_date=date(2026, 1, 1), basic_salary=Decimal("9000"),
            currency=self.currency, national_id="29901011234567",
        )
        serializer = EmployeeSerializer(data=self.payload(code="EMP-NEW"))
        self.assertFalse(serializer.is_valid())
        self.assertIn("national_id", serializer.errors)

    def test_insured_employee_requires_positive_insurance_wage(self):
        serializer = EmployeeSerializer(data=self.payload(insurance_wage="0"))
        self.assertFalse(serializer.is_valid())
        self.assertIn("insurance_wage", serializer.errors)

    def test_retirement_status_requires_pension_date(self):
        serializer = EmployeeSerializer(data=self.payload(employment_status="retired", pension_date=None))
        self.assertFalse(serializer.is_valid())
        self.assertIn("pension_date", serializer.errors)

    def test_retirement_is_rejected_before_configured_retirement_age(self):
        serializer = EmployeeSerializer(data=self.payload(
            birth_date="1970-01-01", employment_status="retired", pension_date="2026-11-30",
        ))
        self.assertFalse(serializer.is_valid())
        self.assertIn("pension_date", serializer.errors)

    def test_retirement_uses_effective_company_rule_age_of_61(self):
        from hr.models import PayrollRuleSet
        PayrollRuleSet.objects.create(
            company=self.company, country="EG", name="قاعدة تقاعد 61",
            effective_from=date(2026, 1, 1), retirement_age=61,
            configuration={},
        )
        too_early = EmployeeSerializer(data=self.payload(
            birth_date="1966-12-01", employment_status="retired", pension_date="2026-11-30",
        ))
        self.assertFalse(too_early.is_valid())
        self.assertIn("pension_date", too_early.errors)
        eligible = EmployeeSerializer(data=self.payload(
            code="EMP-002", birth_date="1965-11-30",
            employment_status="retired", pension_date="2026-11-30",
        ))
        self.assertTrue(eligible.is_valid(), eligible.errors)

    def test_retirement_status_accepts_pension_date_and_stops_future_payroll_status(self):
        serializer = EmployeeSerializer(data=self.payload(
            employment_status="retired", pension_date="2026-11-30",
        ))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        employee = serializer.save()
        self.assertEqual(employee.status, Employee.Status.RETIRED)
        self.assertEqual(employee.termination_date, date(2026, 11, 30))

    def test_resignation_requires_end_date_and_stops_future_payroll_status(self):
        missing_date = EmployeeSerializer(data=self.payload(employment_status="resigned"))
        self.assertFalse(missing_date.is_valid())
        self.assertIn("termination_date", missing_date.errors)
        serializer = EmployeeSerializer(data=self.payload(
            employment_status="resigned", termination_date="2026-11-30",
        ))
        self.assertTrue(serializer.is_valid(), serializer.errors)
        employee = serializer.save()
        self.assertEqual(employee.status, Employee.Status.RESIGNED)
        self.assertEqual(employee.termination_date, date(2026, 11, 30))
