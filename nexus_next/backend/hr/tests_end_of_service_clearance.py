from datetime import date
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import User
from accounting.models import ChartOfAccount
from assets.models import FixedAsset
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

    def test_custody_clearance_is_blocked_while_active_fixed_assets_remain_assigned(self):
        asset_account = ChartOfAccount.objects.create(
            company=self.company, code="1500", name_ar="الأصول الثابتة", nature="asset",
        )
        accumulated_account = ChartOfAccount.objects.create(
            company=self.company, code="1590", name_ar="مجمع الإهلاك", nature="asset",
        )
        depreciation_account = ChartOfAccount.objects.create(
            company=self.company, code="6100", name_ar="مصروف الإهلاك", nature="expense",
        )
        cash_account = ChartOfAccount.objects.create(
            company=self.company, code="1100", name_ar="البنك", nature="asset",
        )
        disposal_account = ChartOfAccount.objects.create(
            company=self.company, code="7100", name_ar="أرباح استبعاد الأصول", nature="revenue",
        )
        asset = FixedAsset.objects.create(
            company=self.company, branch=self.branch, code="FA-HR-CLEAR-01",
            name_ar="حاسب محمول بعهدة الموظف", custodian_employee=self.employee,
            custodian=self.employee.full_name_ar,
            acquisition_date=date(2025, 1, 1), depreciation_start_date=date(2025, 1, 1),
            original_cost=Decimal("30000"), useful_life_months=36,
            asset_account=asset_account,
            accumulated_depreciation_account=accumulated_account,
            depreciation_expense_account=depreciation_account,
            acquisition_counter_account=cash_account,
            disposal_gain_loss_account=disposal_account,
        )
        url = f"/api/hr/end-of-service-settlements/{self.settlement.pk}/clear-custody/"
        blocked = self.client.post(
            url, {"notes": "تمت مراجعة الأوراق"}, format="json",
        )
        self.assertEqual(blocked.status_code, 400, blocked.data)
        self.assertIn("assets", blocked.data)
        self.settlement.refresh_from_db()
        self.assertFalse(self.settlement.custody_cleared)

        # The asset workflow clears the employee assignment only after an
        # approved handover movement; model the resulting persisted state here.
        asset.custodian_employee = None
        asset.custodian = "مخزن الشركة"
        asset.save(update_fields=("custodian_employee", "custodian"))
        cleared = self.client.post(
            url, {"notes": "تم تسليم الأصل للمخزن واعتماد حركة العهدة."}, format="json",
        )
        self.assertEqual(cleared.status_code, 200, cleared.data)
        self.settlement.refresh_from_db()
        self.assertTrue(self.settlement.custody_cleared)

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
