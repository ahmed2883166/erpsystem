from datetime import date
from decimal import Decimal
from unittest.mock import patch
from io import StringIO

from django.core.management import call_command
from django.core.exceptions import ValidationError as DjangoValidationError

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from accounting.models import AccrualSchedule, ChartOfAccount, CostCenter, JournalEntry, JournalLine
from accounting.services import post_journal
from companies.models import Branch, Company, CompanyMembership, Currency, FiscalPeriod, FiscalYear


class AccrualScheduleApiTests(APITestCase):
    def setUp(self):
        currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري", decimal_places=2)
        self.company = Company.objects.create(
            code="ACCRUAL-TEST", name_ar="شركة اختبار التسويات", country="EG",
            activity="commercial", base_currency=currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الفرع الرئيسي",
        )
        self.year = FiscalYear.objects.create(
            company=self.company, name="2026", start_date="2026-01-01", end_date="2026-12-31",
        )
        self.user = get_user_model().objects.create_user(
            username="accrual-admin", password="test-password",
        )
        CompanyMembership.objects.create(
            user=self.user, company=self.company, role="admin", all_branches=True,
        )
        self.client.force_authenticate(self.user)
        self.expense = self.account("5100", "مصروف إيجار", "expense")
        self.prepaid = self.account("1200", "مصروفات مقدمة", "asset")
        self.revenue = self.account("4100", "إيرادات خدمات", "revenue")
        self.deferred = self.account("2200", "إيرادات مقدمة", "liability")
        self.receivable = self.account("1300", "إيرادات مستحقة", "asset")
        self.payable = self.account("2300", "مصروفات مستحقة", "liability")
        self.bank = self.account("1100", "البنك", "asset")

    def account(self, code, name, nature):
        return ChartOfAccount.objects.create(
            company=self.company, code=code, name_ar=name, nature=nature,
            is_group=False, allow_posting=True,
        )


    def posted_source_journal(self, number, debit_account, credit_account):
        entry = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number=number, entry_date="2026-01-01",
            description="قيد مصدر لاختبار التسوية", created_by=self.user,
        )
        JournalLine.objects.create(
            entry=entry, account=debit_account, debit=Decimal("100.00"), credit=0,
            description="مدين",
        )
        JournalLine.objects.create(
            entry=entry, account=credit_account, debit=0, credit=Decimal("100.00"),
            description="دائن",
        )
        return post_journal(entry.pk, actor=self.user)

    def payload(self, kind="prepaid_expense", debit=None, credit=None):
        pairs = {
            "prepaid_expense": (self.expense, self.prepaid),
            "deferred_revenue": (self.deferred, self.revenue),
            "accrued_expense": (self.expense, self.payable),
            "accrued_revenue": (self.receivable, self.revenue),
        }
        debit_account, credit_account = pairs[kind]
        return {
            "company": self.company.pk, "branch": self.branch.pk, "fiscal_year": self.year.pk,
            "kind": kind, "description": "تسوية اختبارية", "start_date": "2026-01-01",
            "end_date": "2026-03-31", "total_amount": "100.00",
            "debit_account": (debit or debit_account).pk,
            "credit_account": (credit or credit_account).pk,
        }

    def create_schedule(self, payload=None):
        response = self.client.post(
            "/api/accounting/accrual-schedules/", payload or self.payload(), format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_all_four_accrual_kinds_validate_account_nature(self):
        for kind in ("prepaid_expense", "deferred_revenue", "accrued_expense", "accrued_revenue"):
            with self.subTest(kind=kind):
                result = self.client.post(
                    "/api/accounting/accrual-schedules/", self.payload(kind), format="json",
                )
                self.assertEqual(result.status_code, 201, result.data)

    def test_schedule_spreads_rounding_difference_to_last_period(self):
        result = self.create_schedule()
        self.assertEqual(len(result["installments"]), 3)
        amounts = [Decimal(row["amount"]) for row in result["installments"]]
        self.assertEqual(amounts, [Decimal("34.44"), Decimal("31.11"), Decimal("34.45")])
        self.assertEqual(sum(amounts), Decimal("100.00"))
        self.assertEqual(result["status"], AccrualSchedule.Status.DRAFT)

    def test_approval_is_blocked_when_a_schedule_fiscal_year_was_closed(self):
        result = self.create_schedule()
        closed = self.client.post(
            f"/api/setup/fiscal-years/{self.year.pk}/close/", {}, format="json",
        )
        self.assertEqual(closed.status_code, 200, closed.data)

        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 400, approval.data)
        self.assertIn("مغلقة", str(approval.data))
        schedule = AccrualSchedule.objects.get(pk=result["id"])
        self.assertEqual(schedule.status, AccrualSchedule.Status.DRAFT)

    def test_approval_and_posting_create_one_balanced_journal_per_installment(self):
        result = self.create_schedule()
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 200, approval.data)
        for installment in result["installments"]:
            posted = self.client.post(
                f"/api/accounting/accrual-schedules/{result['id']}/post/",
                {"installment": installment["id"]}, format="json",
            )
            self.assertEqual(posted.status_code, 200, posted.data)
        schedule = AccrualSchedule.objects.get(pk=result["id"])
        self.assertEqual(schedule.status, AccrualSchedule.Status.COMPLETED)
        journals = JournalEntry.objects.filter(accrual_installment__schedule=schedule)
        self.assertEqual(journals.count(), 3)
        for journal in journals:
            self.assertEqual(journal.status, JournalEntry.Status.POSTED)
            self.assertEqual(journal.source_type, JournalEntry.Source.ACCRUAL)
            self.assertEqual(
                sum(journal.lines.values_list("debit", flat=True)),
                sum(journal.lines.values_list("credit", flat=True)),
            )
        duplicate = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/post/",
            {"installment": result["installments"][0]["id"]}, format="json",
        )
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.assertEqual(
            JournalEntry.objects.filter(accrual_installment__schedule=schedule).count(), 3,
        )


    def test_source_journal_must_support_the_selected_balance_sheet_account(self):
        source = self.posted_source_journal("SRC-VALID", self.prepaid, self.bank)
        payload = self.payload()
        payload["source_journal"] = source.pk
        result = self.client.post("/api/accounting/accrual-schedules/", payload, format="json")
        self.assertEqual(result.status_code, 201, result.data)

    def test_source_journal_balance_cannot_be_reserved_by_multiple_schedules(self):
        source = self.posted_source_journal("SRC-RESERVED", self.prepaid, self.bank)
        first_payload = self.payload()
        first_payload["source_journal"] = source.pk
        first = self.client.post(
            "/api/accounting/accrual-schedules/", first_payload, format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)

        second_payload = self.payload()
        second_payload["total_amount"] = "1.00"
        second_payload["source_journal"] = source.pk
        second = self.client.post(
            "/api/accounting/accrual-schedules/", second_payload, format="json",
        )
        self.assertEqual(second.status_code, 400, second.data)
        self.assertEqual(AccrualSchedule.objects.filter(source_journal=source).count(), 1)

    def test_source_journal_balance_side_is_correct_for_all_accrual_kinds(self):
        source_cases = {
            "prepaid_expense": (self.prepaid, self.bank),
            "deferred_revenue": (self.bank, self.deferred),
            "accrued_expense": (self.expense, self.payable),
            "accrued_revenue": (self.receivable, self.revenue),
        }
        for index, (kind, (debit_account, credit_account)) in enumerate(source_cases.items(), start=1):
            with self.subTest(kind=kind):
                source = self.posted_source_journal(
                    f"SRC-KIND-{index}", debit_account, credit_account,
                )
                payload = self.payload(kind)
                payload["source_journal"] = source.pk
                result = self.client.post(
                    "/api/accounting/accrual-schedules/", payload, format="json",
                )
                self.assertEqual(result.status_code, 201, result.data)

    def test_source_journal_cannot_be_reversed_after_an_accrual_installment_posts(self):
        source = self.posted_source_journal("SRC-HAS-POSTED-ACCRUAL", self.prepaid, self.bank)
        payload = self.payload()
        payload["source_journal"] = source.pk
        result = self.create_schedule(payload)
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 200, approval.data)
        posted = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/post/",
            {"installment": result["installments"][0]["id"]}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)

        reversal = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="SRC-HAS-POSTED-ACCRUAL-REV", entry_date="2026-02-01",
            description="محاولة عكس قيد له استحقاق مرحّل", reversal_of=source,
            created_by=self.user,
        )
        JournalLine.objects.create(
            entry=reversal, account=self.bank, debit=Decimal("100.00"), credit=0,
            description="عكس البنك",
        )
        JournalLine.objects.create(
            entry=reversal, account=self.prepaid, debit=0, credit=Decimal("100.00"),
            description="عكس المصروف المقدم",
        )
        with self.assertRaises(DjangoValidationError):
            post_journal(reversal.pk, actor=self.user)

        source.refresh_from_db()
        self.assertEqual(source.status, JournalEntry.Status.POSTED)
        reversal.refresh_from_db()
        self.assertEqual(reversal.status, JournalEntry.Status.DRAFT)

    def test_approved_unposted_schedule_can_be_cancelled_before_source_reversal(self):
        source = self.posted_source_journal("SRC-REVERSED", self.prepaid, self.bank)
        payload = self.payload()
        payload["source_journal"] = source.pk
        result = self.create_schedule(payload)
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 200, approval.data)

        reversal = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="SRC-REVERSED-REV", entry_date="2026-01-02",
            description="عكس القيد المرجعي", reversal_of=source, created_by=self.user,
        )
        JournalLine.objects.create(
            entry=reversal, account=self.bank, debit=Decimal("100.00"), credit=0,
            description="عكس البنك",
        )
        JournalLine.objects.create(
            entry=reversal, account=self.prepaid, debit=0, credit=Decimal("100.00"),
            description="عكس المصروف المقدم",
        )
        with self.assertRaises(DjangoValidationError):
            post_journal(reversal.pk, actor=self.user)
        source.refresh_from_db()
        self.assertEqual(source.status, JournalEntry.Status.POSTED)

        cancelled = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/cancel/",
            {"reason": "لم يبدأ الترحيل"}, format="json",
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.data)
        schedule = AccrualSchedule.objects.get(pk=result["id"])
        self.assertEqual(schedule.status, AccrualSchedule.Status.CANCELLED)

        post_journal(reversal.pk, actor=self.user)
        source.refresh_from_db()
        self.assertEqual(source.status, JournalEntry.Status.REVERSED)

        posting = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/post/",
            {"installment": result["installments"][0]["id"]}, format="json",
        )
        self.assertEqual(posting.status_code, 400, posting.data)
        self.assertFalse(schedule.installments.filter(journal_entry__isnull=False).exists())

    def test_approved_schedule_with_posted_installment_cannot_be_cancelled(self):
        result = self.create_schedule()
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 200, approval.data)
        installment = result["installments"][0]
        posted = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/post/",
            {"installment": installment["id"]}, format="json",
        )
        self.assertEqual(posted.status_code, 200, posted.data)
        cancelled = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/cancel/", {}, format="json",
        )
        self.assertEqual(cancelled.status_code, 400, cancelled.data)
        self.assertEqual(
            AccrualSchedule.objects.get(pk=result["id"]).status,
            AccrualSchedule.Status.APPROVED,
        )

    def test_unrelated_source_journal_is_rejected(self):
        source = self.posted_source_journal("SRC-INVALID", self.bank, self.revenue)
        payload = self.payload()
        payload["source_journal"] = source.pk
        result = self.client.post("/api/accounting/accrual-schedules/", payload, format="json")
        self.assertEqual(result.status_code, 400, result.data)
        self.assertFalse(AccrualSchedule.objects.exists())

    def test_wrong_account_nature_is_rejected_without_creating_schedule(self):
        response = self.client.post(
            "/api/accounting/accrual-schedules/",
            self.payload("prepaid_expense", debit=self.prepaid),
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(AccrualSchedule.objects.exists())


    def test_inactive_cost_center_is_rejected_for_new_accrual_schedule(self):
        center = CostCenter.objects.create(
            company=self.company, code="INACTIVE", name_ar="مركز تكلفة موقوف",
            is_active=False,
        )
        payload = self.payload()
        payload["cost_center"] = center.pk
        response = self.client.post(
            "/api/accounting/accrual-schedules/", payload, format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(AccrualSchedule.objects.exists())

    def test_closed_fiscal_period_blocks_schedule_creation(self):
        FiscalPeriod.objects.create(
            fiscal_year=self.year, branch=None, name="January",
            start_date="2026-01-01", end_date="2026-01-31",
            status=FiscalPeriod.Status.CLOSED,
        )
        response = self.client.post(
            "/api/accounting/accrual-schedules/", self.payload(), format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(AccrualSchedule.objects.exists())

    def test_schedule_crosses_fiscal_year_and_assigns_installments_to_correct_year(self):
        next_year = FiscalYear.objects.create(
            company=self.company, name="2027", start_date="2027-01-01", end_date="2027-12-31",
        )
        payload = self.payload()
        payload["start_date"] = "2026-12-15"
        payload["end_date"] = "2027-01-15"
        result = self.create_schedule(payload)
        self.assertEqual(len(result["installments"]), 2)
        self.assertEqual(
            [row["fiscal_year"] for row in result["installments"]],
            [self.year.pk, next_year.pk],
        )
        self.assertEqual(
            [(row["period_start"], row["period_end"]) for row in result["installments"]],
            [("2026-12-15", "2026-12-31"), ("2027-01-01", "2027-01-15")],
        )
        amounts = [Decimal(row["amount"]) for row in result["installments"]]
        self.assertEqual(amounts, [Decimal("53.13"), Decimal("46.87")])
        self.assertEqual(sum(amounts), Decimal("100.00"))


    def test_manual_action_cannot_post_a_future_installment(self):
        payload = self.payload()
        payload["start_date"] = "2026-02-01"
        payload["end_date"] = "2026-04-30"
        result = self.create_schedule(payload)
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 200, approval.data)

        with patch("accounting.accruals.timezone.localdate", return_value=date(2026, 1, 15)):
            response = self.client.post(
                f"/api/accounting/accrual-schedules/{result['id']}/post/",
                {"installment": result["installments"][0]["id"]}, format="json",
            )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(
            AccrualSchedule.objects.get(pk=result["id"]).installments.filter(
                journal_entry__isnull=False
            ).exists()
        )

    def test_daily_command_posts_only_due_approved_installments_once(self):
        result = self.create_schedule()
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 200, approval.data)

        before_due = StringIO()
        call_command("post_due_accruals", as_of="2026-01-30", stdout=before_due)
        schedule = AccrualSchedule.objects.get(pk=result["id"])
        self.assertFalse(schedule.installments.filter(journal_entry__isnull=False).exists())

        due = StringIO()
        call_command("post_due_accruals", as_of="2026-01-31", stdout=due)
        self.assertEqual(schedule.installments.filter(journal_entry__isnull=False).count(), 1)

        repeated = StringIO()
        call_command("post_due_accruals", as_of="2026-01-31", stdout=repeated)
        self.assertEqual(schedule.installments.filter(journal_entry__isnull=False).count(), 1)
        self.assertEqual(
            JournalEntry.objects.filter(accrual_installment__schedule=schedule).count(), 1,
        )

    def test_accountant_cannot_approve_schedule(self):
        accountant = get_user_model().objects.create_user(
            username="accrual-accountant", password="test-password",
        )
        CompanyMembership.objects.create(
            user=accountant, company=self.company, role="accountant", all_branches=True,
        )
        result = self.create_schedule()
        self.client.force_authenticate(accountant)
        approval = self.client.post(
            f"/api/accounting/accrual-schedules/{result['id']}/approve/", {}, format="json",
        )
        self.assertEqual(approval.status_code, 403, approval.data)
        self.assertEqual(
            AccrualSchedule.objects.get(pk=result["id"]).status, AccrualSchedule.Status.DRAFT,
        )
