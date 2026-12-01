from datetime import date
from decimal import Decimal

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from companies.models import Branch, Company, CompanyMembership, Currency
from hr.models import Employee


@override_settings(
    FIELD_ENCRYPTION_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    FIELD_HASH_KEY="admrail-test-insurance-benefits-key",
)
class EmployeeInsuranceAndBenefitsApiTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="HR-INS-BENEFITS", name_ar="شركة اختبار التأمين والمزايا",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.admin = User.objects.create_user(username="hr-ins-benefits-admin", password="test-password")
        CompanyMembership.objects.create(
            user=self.admin, company=self.company, role="admin", all_branches=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="EMP-INS-01", full_name_ar="موظف التأمين",
            branch=self.branch, hire_date=date(2020, 1, 1),
            insurance_number="123456789", insurance_wage=Decimal("8000"),
            basic_salary=Decimal("10000"), currency=self.currency,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_insurance_enrollment_and_wage_history_update_employee_profile(self):
        enrolled = self.client.post("/api/hr/insurance-events/", {
            "employee": self.employee.pk, "action": "enrolled",
            "effective_date": "2026-01-01", "insurance_wage_snapshot": "8000",
            "reference": "INS-001", "notes": "بدء الاشتراك",
        }, format="json")
        self.assertEqual(enrolled.status_code, 201, enrolled.data)
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.is_insured)
        self.assertEqual(self.employee.insurance_wage, Decimal("8000.0000"))

        changed = self.client.post("/api/hr/insurance-events/", {
            "employee": self.employee.pk, "action": "wage_changed",
            "effective_date": "2026-07-01", "insurance_wage_snapshot": "9500",
            "reference": "INS-002",
        }, format="json")
        self.assertEqual(changed.status_code, 201, changed.data)
        self.employee.refresh_from_db()
        self.assertTrue(self.employee.is_insured)
        self.assertEqual(self.employee.insurance_wage, Decimal("9500.0000"))

    def test_benefit_can_be_ended_without_deleting_its_history(self):
        created = self.client.post("/api/hr/employee-benefits/", {
            "employee": self.employee.pk, "benefit_type": "health", "name": "تأمين طبي",
            "provider": "شركة اختبار", "policy_reference": "MED-001",
            "effective_from": "2026-01-01", "effective_to": None,
            "monthly_company_cost": "500", "monthly_employee_share": "50",
            "status": "active", "notes": "وثيقة سنوية",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        benefit_id = created.data["id"]

        ended = self.client.patch(
            f"/api/hr/employee-benefits/{benefit_id}/",
            {"status": "ended", "effective_to": "2026-11-30"},
            format="json",
        )
        self.assertEqual(ended.status_code, 200, ended.data)
        self.assertEqual(ended.data["status"], "ended")
        self.assertEqual(self.client.get(
            f"/api/hr/employee-benefits/{benefit_id}/",
        ).status_code, 200)
