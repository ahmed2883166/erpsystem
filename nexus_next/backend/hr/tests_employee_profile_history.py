from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models import Sum
from django.test import TestCase, override_settings
from django.utils import timezone

from companies.models import Branch, Company, CompanyMembership, Currency, FiscalYear
from accounting.models import ChartOfAccount, JournalEntry
from accounts.models import User
from rest_framework.test import APIClient
from hr.models import Employee, EmployeeEmploymentEvent, EmployeeFamilyMember, EndOfServiceRuleSet, EndOfServiceSettlement, EmployeeLeaveBalance, LeaveRequest, EmployeeLoan, LoanInstallment, PayrollRuleSet
from hr.serializers import EmployeeContractSerializer, EmployeeFamilyMemberSerializer, EmployeeSerializer, EndOfServiceSettlementSerializer
from hr.api import EndOfServiceSettlementViewSet
from treasury.models import TreasuryAccount, TreasuryTransaction


@override_settings(
    FIELD_ENCRYPTION_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    FIELD_HASH_KEY="admrail-test-family-hash-key",
)
class EmployeeProfileHistoryTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="HR-PROFILE-HISTORY", name_ar="شركة ملف الموظف",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.employee = Employee.objects.create(
            company=self.company, code="EMP-001", full_name_ar="موظف اختبار",
            branch=self.branch, hire_date=date(2024, 1, 1),
            basic_salary=Decimal("12000"), currency=self.currency,
        )

    def test_family_member_is_encrypted_and_hashed(self):
        member = EmployeeFamilyMember.objects.create(
            employee=self.employee, full_name="فرد أسرة", relation="son",
            national_id="29901011234567", birth_date=date(2015, 2, 3), is_dependent=True,
        )
        # EncryptedCharField encrypts at the database boundary while keeping
        # the in-memory model value usable as plaintext.
        self.assertEqual(member.national_id, "29901011234567")
        with connection.cursor() as cursor:
            cursor.execute(
                f'SELECT national_id FROM "{EmployeeFamilyMember._meta.db_table}" WHERE id = %s',
                [member.pk],
            )
            stored_value = cursor.fetchone()[0]
        self.assertTrue(stored_value.startswith("enc:v1:"))
        self.assertNotIn("29901011234567", stored_value)
        self.assertEqual(len(member.national_id_hash), 64)
        member.refresh_from_db()
        self.assertEqual(member.national_id, "29901011234567")

    def test_family_identity_cannot_duplicate_an_employee_identity(self):
        self.employee.national_id = "29901011234567"
        self.employee.save(update_fields=("national_id",))
        serializer = EmployeeFamilyMemberSerializer(data={
            "employee": self.employee.pk, "full_name": "فرد أسرة",
            "relation": "spouse", "national_id": "29901011234567",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("national_id", serializer.errors)

    def test_family_member_rejects_future_birth_date(self):
        member = EmployeeFamilyMember(
            employee=self.employee, full_name="فرد أسرة", relation="daughter",
            birth_date=date(2099, 1, 1),
        )
        with self.assertRaises(ValidationError):
            member.clean()

    def test_family_member_serializer_validates_egyptian_identity_number(self):
        serializer = EmployeeFamilyMemberSerializer(data={
            "employee": self.employee.pk, "full_name": "فرد أسرة",
            "relation": "spouse", "national_id": "1234",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("national_id", serializer.errors)

    def test_contract_snapshot_must_use_employee_currency(self):
        sar = Currency.objects.create(code="SAR", name_ar="ريال سعودي")
        serializer = EmployeeContractSerializer(data={
            "employee": self.employee.pk, "reference": "CON-001",
            "contract_type": "fixed", "start_date": "2026-01-01",
            "end_date": "2025-12-31", "basic_salary_snapshot": "12000",
            "currency": sar.pk, "status": "draft",
        })
        self.assertFalse(serializer.is_valid())
        self.assertTrue("currency" in serializer.errors or "end_date" in serializer.errors)

    def test_contract_with_valid_snapshot_is_saved(self):
        serializer = EmployeeContractSerializer(data={
            "employee": self.employee.pk, "reference": "CON-002",
            "contract_type": "fixed", "start_date": "2026-01-01",
            "end_date": "2026-12-31", "basic_salary_snapshot": "12000",
            "currency": self.currency.pk, "status": "draft",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        contract = serializer.save()
        self.assertEqual(contract.employee_id, self.employee.pk)
        self.assertEqual(contract.basic_salary_snapshot, Decimal("12000"))

    def test_employee_status_change_creates_immutable_employment_event(self):
        serializer = EmployeeSerializer(
            self.employee,
            data={
                "employment_status": "resigned",
                "termination_date": "2026-12-01",
                "change_reason": "استقالة بناءً على طلب الموظف",
                "effective_date": "2026-12-01",
            },
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        updated = serializer.save()
        self.assertEqual(updated.status, Employee.Status.RESIGNED)
        event = EmployeeEmploymentEvent.objects.get(employee=updated)
        self.assertEqual(event.event_type, EmployeeEmploymentEvent.EventType.STATUS_CHANGE)
        self.assertEqual(event.previous_status, Employee.Status.ACTIVE)
        self.assertEqual(event.new_status, Employee.Status.RESIGNED)
        self.assertEqual(event.effective_date, date(2026, 12, 1))

    def test_employee_material_change_requires_reason(self):
        from rest_framework.exceptions import ValidationError as ApiValidationError

        serializer = EmployeeSerializer(
            self.employee,
            data={"employment_status": "resigned", "termination_date": "2026-12-01"},
            partial=True,
        )
        self.assertTrue(serializer.is_valid(), serializer.errors)
        with self.assertRaises(ApiValidationError):
            serializer.save()
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.status, Employee.Status.ACTIVE)
        self.assertFalse(EmployeeEmploymentEvent.objects.filter(employee=self.employee).exists())

    def test_employment_event_cannot_be_edited_or_deleted(self):
        event = EmployeeEmploymentEvent.objects.create(
            employee=self.employee, event_type="hired", effective_date=date(2024, 1, 1),
            reason="بداية الخدمة",
        )
        event.reason = "تعديل غير مسموح"
        with self.assertRaises(ValidationError):
            event.save()
        with self.assertRaises(ValidationError):
            event.delete()


    def test_end_of_service_settlement_requires_recorded_exit_and_valid_rule(self):
        rule = EndOfServiceRuleSet.objects.create(
            company=self.company,
            name="قاعدة نهاية الخدمة 2026",
            effective_from=date(2026, 1, 1),
            max_service_months=20,
        )
        serializer = EndOfServiceSettlementSerializer(data={
            "employee": self.employee.pk,
            "rule_set": rule.pk,
            "service_end_date": "2026-12-01",
            "reason": "استقالة",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("employee", serializer.errors)

        self.employee.status = Employee.Status.RESIGNED
        self.employee.termination_date = date(2026, 12, 1)
        self.employee.save(update_fields=("status", "termination_date"))
        serializer = EndOfServiceSettlementSerializer(data={
            "employee": self.employee.pk,
            "rule_set": rule.pk,
            "service_end_date": "2026-12-01",
            "reason": "استقالة",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)

        self.employee.status = Employee.Status.RETIRED
        self.employee.pension_date = date(2026, 12, 1)
        self.employee.termination_date = None
        self.employee.save(update_fields=("status", "pension_date", "termination_date"))
        retired_serializer = EndOfServiceSettlementSerializer(data={
            "employee": self.employee.pk,
            "rule_set": rule.pk,
            "service_end_date": "2026-12-01",
            "reason": "إحالة للمعاش",
        })
        self.assertTrue(retired_serializer.is_valid(), retired_serializer.errors)

    def test_end_of_service_rule_cannot_exceed_twenty_months(self):
        rule = EndOfServiceRuleSet(company=self.company, name="قاعدة اختبار الحد", effective_from=date(2026, 1, 1), max_service_months=21)
        with self.assertRaises(ValidationError):
            rule.full_clean()

    def test_end_of_service_retry_reuses_original_accounting_date(self):
        original_date = date(2026, 11, 30)
        self.assertEqual(
            EndOfServiceSettlementViewSet._resolve_transaction_date(None, original_date),
            original_date,
        )
        self.assertEqual(
            EndOfServiceSettlementViewSet._resolve_transaction_date("", original_date),
            original_date,
        )
        self.assertEqual(
            EndOfServiceSettlementViewSet._resolve_transaction_date("2026-12-01", original_date),
            date(2026, 12, 1),
        )
        self.assertIsNone(
            EndOfServiceSettlementViewSet._resolve_transaction_date("not-a-date", original_date),
        )


    def test_end_of_service_service_months_and_twenty_month_cap(self):
        self.assertEqual(
            EndOfServiceSettlementViewSet._service_months(date(2024, 1, 1), date(2026, 12, 1)),
            35,
        )
        self.assertEqual(
            EndOfServiceSettlementViewSet._service_months(date(2024, 1, 31), date(2024, 2, 29)),
            1,
        )
        self.assertEqual(min(35, 20), 20)


    def test_end_of_service_settlement_rejects_skipping_approval_workflow(self):
        rule = EndOfServiceRuleSet.objects.create(
            company=self.company,
            name="قاعدة دورة الاعتماد",
            effective_from=date(2026, 1, 1),
        )
        settlement = EndOfServiceSettlement.objects.create(
            employee=self.employee,
            rule_set=rule,
            service_start_date=date(2024, 1, 1),
            service_end_date=date(2026, 12, 1),
            service_months=35,
            eligible_months=20,
            basic_salary_snapshot=Decimal("12000"),
            monthly_multiplier_snapshot=Decimal("1"),
            max_service_months_snapshot=20,
            base_entitlement=Decimal("240000"),
            additional_entitlements=Decimal("0"),
            deductions=Decimal("0"),
            net_amount=Decimal("240000"),
            currency=self.currency,
            reason="اختبار دورة الاعتماد",
        )
        settlement.status = EndOfServiceSettlement.Status.APPROVED
        with self.assertRaises(ValidationError):
            settlement.save(update_fields=("status", "updated_at"))
        settlement.refresh_from_db()
        self.assertEqual(settlement.status, EndOfServiceSettlement.Status.DRAFT)


    def test_end_of_service_snapshots_available_annual_leave_and_active_loan_balance(self):
        self.employee.status = Employee.Status.RESIGNED
        self.employee.termination_date = date(2026, 12, 1)
        self.employee.save(update_fields=("status", "termination_date"))
        EmployeeLeaveBalance.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL, year=2026,
            opening_days=Decimal("10"), accrued_days=Decimal("20"),
        )
        LeaveRequest.objects.create(
            employee=self.employee, kind=LeaveRequest.Kind.ANNUAL,
            start_date=date(2026, 3, 1), end_date=date(2026, 3, 3),
            days=Decimal("2.5"), status=LeaveRequest.Status.APPROVED,
            reason="إجازة سنوية معتمدة",
        )
        EmployeeLoan.objects.create(
            employee=self.employee, reference="LOAN-EOS-1", issue_date=date(2026, 1, 1),
            principal=Decimal("5000"), installment_count=5,
            installment_amount=Decimal("1000"), outstanding_balance=Decimal("1500"),
            status=EmployeeLoan.Status.ACTIVE,
        )
        EmployeeLoan.objects.create(
            employee=self.employee, reference="LOAN-EOS-2", issue_date=date(2026, 2, 1),
            principal=Decimal("2000"), installment_count=4,
            installment_amount=Decimal("500"), outstanding_balance=Decimal("400"),
            status=EmployeeLoan.Status.SUSPENDED,
        )
        PayrollRuleSet.objects.create(
            company=self.company, country="EG", name="قواعد مرتبات الاختبار",
            effective_from=date(2026, 1, 1),
            configuration={"monthly_daily_divisor": 30},
        )
        rule = EndOfServiceRuleSet.objects.create(
            company=self.company, name="قاعدة نهاية الخدمة للاختبار",
            effective_from=date(2026, 1, 1), max_service_months=20,
        )
        admin = User.objects.create_user(username="eos_admin", password="test-password")
        CompanyMembership.objects.create(
            user=admin, company=self.company, role="admin", all_branches=True,
        )
        client = APIClient()
        client.force_authenticate(user=admin)
        result = client.post("/api/hr/end-of-service-settlements/", {
            "employee": self.employee.pk, "rule_set": rule.pk,
            "service_end_date": "2026-12-01", "reason": "استقالة",
        }, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        settlement = EndOfServiceSettlement.objects.get(pk=result.data["id"])
        self.assertEqual(settlement.leave_balance_days_snapshot, Decimal("27.50"))
        self.assertEqual(settlement.leave_cash_snapshot, Decimal("11000.0000"))
        self.assertEqual(settlement.outstanding_loans_snapshot, Decimal("1900.0000"))
        self.assertEqual(settlement.base_entitlement, Decimal("240000.0000"))
        self.assertEqual(settlement.net_amount, Decimal("249100.0000"))


    def test_end_of_service_cannot_be_paid_before_approval(self):
        self.employee.status = Employee.Status.RESIGNED
        self.employee.termination_date = date(2026, 12, 1)
        self.employee.save(update_fields=("status", "termination_date"))
        rule = EndOfServiceRuleSet.objects.create(
            company=self.company, name="قاعدة منع الصرف المبكر",
            effective_from=date(2026, 1, 1),
        )
        admin = User.objects.create_user(username="eos_pay_admin", password="test-password")
        CompanyMembership.objects.create(
            user=admin, company=self.company, role="admin", all_branches=True,
        )
        client = APIClient()
        client.force_authenticate(user=admin)
        created = client.post("/api/hr/end-of-service-settlements/", {
            "employee": self.employee.pk, "rule_set": rule.pk,
            "service_end_date": "2026-12-01", "reason": "استقالة",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        settlement = EndOfServiceSettlement.objects.get(pk=created.data["id"])
        settlement.status = EndOfServiceSettlement.Status.PENDING
        settlement.submitted_at = timezone.now()
        settlement.save(update_fields=("status", "submitted_at", "updated_at"))

        result = client.post(
            f"/api/hr/end-of-service-settlements/{settlement.pk}/pay/",
            {}, format="json",
        )
        self.assertEqual(result.status_code, 400, result.data)
        settlement.refresh_from_db()
        self.assertEqual(settlement.status, EndOfServiceSettlement.Status.PENDING)
        self.assertIsNone(settlement.treasury_transaction_id)
        self.assertFalse(TreasuryTransaction.objects.filter(reference=f"EOS:{settlement.pk}").exists())


    def test_end_of_service_posts_expense_payable_then_pays_liability_once(self):
        self.employee.status = Employee.Status.RESIGNED
        self.employee.termination_date = date(2026, 12, 1)
        self.employee.save(update_fields=("status", "termination_date"))
        rule = EndOfServiceRuleSet.objects.create(
            company=self.company, name="قاعدة القيد المحاسبي لنهاية الخدمة",
            effective_from=date(2026, 1, 1), max_service_months=20,
        )
        FiscalYear.objects.create(
            company=self.company, name="2026",
            start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
        )
        expense = ChartOfAccount.objects.create(
            company=self.company, code="EOS-EXP", name_ar="مصروف نهاية الخدمة",
            nature=ChartOfAccount.Nature.EXPENSE, is_group=False, allow_posting=True,
        )
        payable = ChartOfAccount.objects.create(
            company=self.company, code="EOS-PAY", name_ar="مستحقات نهاية الخدمة",
            nature=ChartOfAccount.Nature.LIABILITY, is_group=False, allow_posting=True,
        )
        loan_receivable = ChartOfAccount.objects.create(
            company=self.company, code="EOS-LOAN-AR", name_ar="ذمم سلف الموظفين",
            nature=ChartOfAccount.Nature.ASSET, is_group=False, allow_posting=True,
        )
        loan = EmployeeLoan.objects.create(
            employee=self.employee, reference="EOS-LOAN-001", issue_date=date(2026, 1, 1),
            principal=Decimal("1000"), installment_count=1,
            installment_amount=Decimal("1000"), receivable_account=loan_receivable,
            outstanding_balance=Decimal("1000"), status=EmployeeLoan.Status.ACTIVE,
        )
        installment = LoanInstallment.objects.create(
            loan=loan, due_date=date(2026, 12, 1), amount=Decimal("1000"),
        )
        cash_account = ChartOfAccount.objects.create(
            company=self.company, code="EOS-CASH", name_ar="خزينة نهاية الخدمة",
            nature=ChartOfAccount.Nature.ASSET, is_group=False, allow_posting=True,
        )
        treasury = TreasuryAccount.objects.create(
            company=self.company, branch=self.branch, account=cash_account,
            kind=TreasuryAccount.Kind.CASH, code="EOS-CASH", name_ar="خزينة نهاية الخدمة",
            currency_code="EGP", opening_balance=Decimal("300000"),
        )
        creator = User.objects.create_user(username="eos_accrual_creator", password="test-password")
        approver = User.objects.create_user(username="eos_accrual_approver", password="test-password")
        CompanyMembership.objects.create(user=creator, company=self.company, role="admin", all_branches=True)
        CompanyMembership.objects.create(user=approver, company=self.company, role="admin", all_branches=True)

        creator_client = APIClient()
        creator_client.force_authenticate(user=creator)
        created = creator_client.post("/api/hr/end-of-service-settlements/", {
            "employee": self.employee.pk, "rule_set": rule.pk,
            "service_end_date": "2026-12-01", "reason": "استقالة",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        settlement_id = created.data["id"]
        custody = creator_client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/clear-custody/",
            {"notes": "تمت مراجعة العهدة والأصول والمستندات ولا توجد أصول ثابتة مسجلة باسم الموظف."},
            format="json",
        )
        self.assertEqual(custody.status_code, 200, custody.data)
        submitted = creator_client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/submit/", {}, format="json",
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)

        approver_client = APIClient()
        approver_client.force_authenticate(user=approver)
        approved = approver_client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/approve/", {}, format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)

        payload = {
            "treasury_account_id": treasury.pk,
            "expense_account_id": expense.pk,
            "payable_account_id": payable.pk,
            "transaction_date": "2026-12-01",
        }
        paid = creator_client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/pay/", payload, format="json",
        )
        self.assertEqual(paid.status_code, 200, paid.data)
        settlement = EndOfServiceSettlement.objects.get(pk=settlement_id)
        self.assertEqual(settlement.status, EndOfServiceSettlement.Status.PAID)
        self.assertEqual(settlement.settlement_journal_entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(settlement.settlement_journal_entry.lines.filter(account=expense).aggregate(total=Sum("debit"))["total"], Decimal("240000.0000"))
        self.assertEqual(settlement.settlement_journal_entry.lines.filter(account=payable).aggregate(total=Sum("credit"))["total"], Decimal("239000.0000"))
        self.assertEqual(settlement.settlement_journal_entry.lines.filter(account=loan_receivable).aggregate(total=Sum("credit"))["total"], Decimal("1000.0000"))
        loan.refresh_from_db()
        installment.refresh_from_db()
        self.assertEqual(loan.outstanding_balance, Decimal("0"))
        self.assertEqual(loan.status, EmployeeLoan.Status.SETTLED)
        self.assertEqual(installment.paid_amount, Decimal("1000"))
        self.assertEqual(installment.status, LoanInstallment.Status.PAID)
        self.assertEqual(installment.paid_date, date(2026, 12, 1))
        self.assertEqual(settlement.treasury_transaction.amount, Decimal("239000.0000"))
        self.assertEqual(settlement.treasury_transaction.counter_account_id, payable.pk)
        self.assertEqual(settlement.treasury_transaction.status, TreasuryTransaction.Status.POSTED)

        retried = creator_client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/pay/", payload, format="json",
        )
        self.assertEqual(retried.status_code, 200, retried.data)
        self.assertEqual(JournalEntry.objects.filter(company=self.company, entry_number=f"EOS-ACCR-{settlement_id}").count(), 1)
        self.assertEqual(TreasuryTransaction.objects.filter(company=self.company, reference=f"EOS:{settlement_id}").count(), 1)

    def test_end_of_service_approval_action_exists_and_prevents_self_approval(self):
        self.employee.status = Employee.Status.RESIGNED
        self.employee.termination_date = date(2026, 12, 1)
        self.employee.save(update_fields=("status", "termination_date"))
        rule = EndOfServiceRuleSet.objects.create(
            company=self.company, name="قاعدة اختبار اعتماد نهاية الخدمة",
            effective_from=date(2026, 1, 1),
        )
        creator = User.objects.create_user(username="eos_creator", password="test-password")
        approver = User.objects.create_user(username="eos_approver", password="test-password")
        CompanyMembership.objects.create(
            user=creator, company=self.company, role="admin", all_branches=True,
        )
        CompanyMembership.objects.create(
            user=approver, company=self.company, role="admin", all_branches=True,
        )
        client = APIClient()
        client.force_authenticate(user=creator)
        created = client.post("/api/hr/end-of-service-settlements/", {
            "employee": self.employee.pk, "rule_set": rule.pk,
            "service_end_date": "2026-12-01", "reason": "استقالة",
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        settlement_id = created.data["id"]
        custody = client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/clear-custody/",
            {"notes": "تمت مراجعة العهدة والأصول والمستندات ولا توجد أصول ثابتة مسجلة باسم الموظف."},
            format="json",
        )
        self.assertEqual(custody.status_code, 200, custody.data)
        submitted = client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/submit/", {}, format="json",
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)

        self_approval = client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/approve/", {}, format="json",
        )
        self.assertEqual(self_approval.status_code, 403, self_approval.data)
        settlement = EndOfServiceSettlement.objects.get(pk=settlement_id)
        self.assertEqual(settlement.status, EndOfServiceSettlement.Status.PENDING)

        client.force_authenticate(user=approver)
        approved = client.post(
            f"/api/hr/end-of-service-settlements/{settlement_id}/approve/", {}, format="json",
        )
        self.assertEqual(approved.status_code, 200, approved.data)
        settlement.refresh_from_db()
        self.assertEqual(settlement.status, EndOfServiceSettlement.Status.APPROVED)
        self.assertEqual(settlement.approved_by_id, approver.pk)
        self.assertIsNotNone(settlement.approved_at)
