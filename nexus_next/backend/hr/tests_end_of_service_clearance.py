from datetime import date
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from companies.models import Branch, Company, CompanyMembership, Currency
from hr.models import Employee, EndOfServiceRuleSet, EndOfServiceSettlement


class EndOfServiceCustodyClearanceTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="HR-EOS-CLEARANCE", name_ar="شركة اختبار إخلاء العهدة",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.admin = User.objects.create_user(username="eos-clearance-admin", password="test-password")
        CompanyMembership.objects.create(
            user=self.admin, company=self.company, role="admin", all_branches=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="EMP-EOS-01", full_name_ar="موظف نهاية خدمة",
            branch=self.branch, hire_date=date(2020, 1, 1),
            termination_date=date(2026, 11, 30), status=Employee.Status.RESIGNED,
            employment_status=Employee.EmploymentStatus.RESIGNED,
            basic_salary=Decimal("10000"), currency=self.currency,
        )
        self.rule = EndOfServiceRuleSet.objects.create(
            company=self.company, name="قاعدة اختبار", effective_from=date(2026, 1, 1),
            monthly_multiplier=Decimal("1"), max_service_months=20,
        )
        self.settlement = EndOfServiceSettlement.objects.create(
            employee=self.employee, rule_set=self.rule,
            service_start_date=date(2020, 1, 1), service_end_date=date(2026, 11, 30),
            service_months=83, eligible_months=20,
            basic_salary_snapshot=Decimal("10000"), monthly_multiplier_snapshot=Decimal("1"),
            max_service_months_snapshot=20, base_entitlement=Decimal("200000"),
            net_amount=Decimal("200000"), currency=self.currency, reason="استقالة",
            created_by=self.admin,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def test_settlement_cannot_be_submitted_before_custody_clearance(self):
        response = self.client.post(
            f"/api/hr/end-of-service-settlements/{self.settlement.pk}/submit/", {}, format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.settlement.refresh_from_db()
        self.assertEqual(self.settlement.status, EndOfServiceSettlement.Status.DRAFT)

    def test_custody_clearance_requires_notes_and_is_audited_before_submission(self):
        url = f"/api/hr/end-of-service-settlements/{self.settlement.pk}/clear-custody/"
        missing_notes = self.client.post(url, {"notes": "   "}, format="json")
        self.assertEqual(missing_notes.status_code, 400)

        cleared = self.client.post(
            url, {"notes": "تمت مراجعة عهدة الموظف والأصول والمستندات وتسليمها."}, format="json",
        )
        self.assertEqual(cleared.status_code, 200, cleared.data)
        self.settlement.refresh_from_db()
        self.assertTrue(self.settlement.custody_cleared)
        self.assertEqual(self.settlement.custody_cleared_by_id, self.admin.pk)
        self.assertIsNotNone(self.settlement.custody_cleared_at)

        submitted = self.client.post(
            f"/api/hr/end-of-service-settlements/{self.settlement.pk}/submit/", {}, format="json",
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)
        self.settlement.refresh_from_db()
        self.assertEqual(self.settlement.status, EndOfServiceSettlement.Status.PENDING)
