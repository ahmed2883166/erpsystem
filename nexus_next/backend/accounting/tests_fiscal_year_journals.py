from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient, APITestCase
from django.db import connection
from django.db.models import Sum
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext

from companies.models import Branch, Company, CompanyMembership, Currency, FiscalYear
from accounting.models import ChartOfAccount, JournalEntry
from audit.models import AuditEvent


class FiscalYearJournalSafetyTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="FY-JOURNAL", name_ar="اختبار قيود السنة", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الفرع الرئيسي"
        )
        self.year = FiscalYear.objects.create(
            company=self.company, name="2026",
            start_date="2026-01-01", end_date="2026-12-31",
        )
        self.admin = get_user_model().objects.create_superuser(
            username="rollup-report-admin", email="rollup-report@example.test", password="test-password"
        )
        self.client.force_authenticate(self.admin)
        self.admin = get_user_model().objects.create_user(
            username="fiscal-journal-admin", password="test-password"
        )
        CompanyMembership.objects.create(
            user=self.admin, company=self.company, role="admin", all_branches=True,
        )
        self.asset = ChartOfAccount.objects.create(
            company=self.company, code="1000", name_ar="نقدية", nature="asset",
            is_group=False, allow_posting=True,
        )
        self.equity = ChartOfAccount.objects.create(
            company=self.company, code="3000", name_ar="حقوق ملكية", nature="equity",
            is_group=False, allow_posting=True,
        )
        self.client.force_authenticate(self.admin)

    def payload(self, source_type, entry_date):
        return {
            "company": self.company.pk,
            "branch": self.branch.pk,
            "fiscal_year": self.year.pk,
            "entry_number": f"{source_type.upper()}-001",
            "entry_date": entry_date,
            "description": "قيد اختبار السنة المالية",
            "source_type": source_type,
            "lines": [
                {"account": self.asset.pk, "debit": "100.0000", "credit": "0"},
                {"account": self.equity.pk, "debit": "0", "credit": "100.0000"},
            ],
        }

    def test_journal_list_uses_100_row_pages_and_summary_is_unpaginated(self):
        JournalEntry.objects.bulk_create([
            JournalEntry(
                company=self.company, branch=self.branch, fiscal_year=self.year,
                entry_number=f"PAGE-{index:03d}", entry_date="2026-06-01",
                description="اختبار ترقيم القيود",
            )
            for index in range(105)
        ])

        page = self.client.get("/api/accounting/journal-entries/?company=%s&page_size=100" % self.company.pk)
        self.assertEqual(page.status_code, 200, page.data)
        self.assertNotIn("count", page.data)
        self.assertEqual(len(page.data["results"]), 100)
        self.assertIsNotNone(page.data["next"])
        self.assertIsNone(page.data["previous"])

        summary = self.client.get("/api/accounting/journal-entries/summary/?company=%s" % self.company.pk)
        self.assertEqual(summary.status_code, 200, summary.data)
        self.assertEqual(summary.data, {"total": 105, "drafts": 105, "posted": 0})

    def test_journal_list_summary_covering_index_is_declared(self):
        index = next(
            (
                item for item in JournalEntry._meta.indexes
                if item.name == "je_company_branch_order_idx"
            ),
            None,
        )
        self.assertIsNotNone(index, "Journal list/summary covering index is missing.")
        self.assertEqual(
            index.fields,
            ["company", "branch", "-entry_date", "-entry_number"],
        )
        self.assertEqual(tuple(index.include), ("status",))

        cursor_index = next(
            (item for item in JournalEntry._meta.indexes if item.name == "je_company_branch_cursor_idx"),
            None,
        )
        self.assertIsNotNone(cursor_index, "Composite keyset index is missing.")
        self.assertEqual(cursor_index.fields, ["company", "branch", "-entry_date", "-id"])
        self.assertEqual(tuple(cursor_index.include), ("status",))

    def test_journal_list_and_summary_resolve_access_scopes_before_counting(self):
        JournalEntry.objects.bulk_create([
            JournalEntry(
                company=self.company, branch=self.branch, fiscal_year=self.year,
                entry_number=f"SCOPE-{index:03d}", entry_date="2026-06-01",
                description="اختبار نطاق الصلاحيات",
            )
            for index in range(3)
        ])

        with CaptureQueriesContext(connection) as captured:
            page = self.client.get(
                "/api/accounting/journal-entries/?company=%s" % self.company.pk
            )
        self.assertEqual(page.status_code, 200, page.data)
        self.assertNotIn("count", page.data)
        self.assertFalse(
            any(
                "COUNT(" in query["sql"].upper()
                and "accounting_journalentry" in query["sql"]
                for query in captured.captured_queries
            ),
            "Keyset journal listing must not issue a total-row COUNT query.",
        )

        with CaptureQueriesContext(connection) as captured:
            summary = self.client.get(
                "/api/accounting/journal-entries/summary/?company=%s" % self.company.pk
            )
        self.assertEqual(summary.status_code, 200, summary.data)
        summary_sql = next(
            query["sql"] for query in captured.captured_queries
            if "COUNT(" in query["sql"].upper()
            and "accounting_journalentry" in query["sql"]
        )
        self.assertNotIn("SELECT DISTINCT", summary_sql.upper())
        self.assertEqual(summary.data, {"total": 3, "drafts": 3, "posted": 0})

    def test_company_admin_can_create_closing_draft_only_on_year_end(self):
        response = self.client.post(
            "/api/accounting/journal-entries/",
            self.payload(JournalEntry.Source.CLOSING, "2026-12-31"),
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["source_type"], JournalEntry.Source.CLOSING)

    def test_opening_and_closing_journals_reject_wrong_dates(self):
        response = self.client.post(
            "/api/accounting/journal-entries/",
            self.payload(JournalEntry.Source.CLOSING, "2026-12-30"),
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(JournalEntry.objects.filter(entry_number="CLOSING-001").exists())

    def test_accountant_cannot_create_opening_or_closing_journals(self):
        accountant = get_user_model().objects.create_user(
            username="fiscal-journal-accountant", password="test-password"
        )
        CompanyMembership.objects.create(
            user=accountant, company=self.company, role="accountant", all_branches=True,
        )
        self.client.force_authenticate(accountant)
        response = self.client.post(
            "/api/accounting/journal-entries/",
            self.payload(JournalEntry.Source.OPENING, "2026-01-01"),
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(JournalEntry.objects.filter(source_type=JournalEntry.Source.OPENING).exists())

    def test_closed_fiscal_year_rejects_new_journal_drafts(self):
        self.year.status = FiscalYear.Status.CLOSED
        self.year.save(update_fields=("status",))
        response = self.client.post(
            "/api/accounting/journal-entries/",
            self.payload(JournalEntry.Source.MANUAL, "2026-06-01"),
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(JournalEntry.objects.filter(entry_number="MANUAL-001").exists())

    def test_duplicate_closing_draft_is_rejected_for_same_branch_and_year(self):
        first = self.client.post(
            "/api/accounting/journal-entries/",
            self.payload(JournalEntry.Source.CLOSING, "2026-12-31"),
            format="json",
        )
        self.assertEqual(first.status_code, 201, first.data)
        second_payload = self.payload(JournalEntry.Source.CLOSING, "2026-12-31")
        second_payload["entry_number"] = "CLOSING-002"
        second = self.client.post(
            "/api/accounting/journal-entries/", second_payload, format="json"
        )
        self.assertEqual(second.status_code, 400, second.data)
        self.assertEqual(
            JournalEntry.objects.filter(
                fiscal_year=self.year, branch=self.branch,
                source_type=JournalEntry.Source.CLOSING,
            ).count(),
            1,
        )

    def test_existing_draft_cannot_be_posted_after_fiscal_year_is_closed(self):
        from accounting.models import JournalLine
        entry = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="DRAFT-BEFORE-CLOSE", entry_date="2026-06-01",
            description="مسودة قبل الإقفال", source_type=JournalEntry.Source.MANUAL,
        )
        JournalLine.objects.create(
            entry=entry, account=self.asset, debit="100.0000", credit="0",
        )
        JournalLine.objects.create(
            entry=entry, account=self.equity, debit="0", credit="100.0000",
        )
        self.year.status = FiscalYear.Status.CLOSED
        self.year.save(update_fields=("status",))
        response = self.client.post(
            f"/api/accounting/journal-entries/{entry.pk}/post/", {}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)

    def test_posting_row_lock_does_not_lock_related_company_or_branch_rows(self):
        from accounting.models import JournalLine

        entry = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="LOCK-SCOPE-001", entry_date="2026-06-01",
            description="اختبار نطاق قفل الترحيل",
        )
        JournalLine.objects.create(
            entry=entry, account=self.asset, debit="100.0000", credit="0",
        )
        JournalLine.objects.create(
            entry=entry, account=self.equity, debit="0", credit="100.0000",
        )

        with CaptureQueriesContext(connection) as captured:
            posted = self.client.post(
                f"/api/accounting/journal-entries/{entry.pk}/post/", {}, format="json"
            )
        self.assertEqual(posted.status_code, 200, posted.data)
        self.assertEqual(posted.data["status"], JournalEntry.Status.POSTED)

        if connection.vendor == "postgresql":
            lock_queries = [
                query["sql"] for query in captured
                if "FOR UPDATE" in query["sql"].upper()
                and "accounting_journalentry" in query["sql"]
            ]
            self.assertTrue(lock_queries, "Expected the journal posting row lock query.")
            self.assertTrue(
                all("FOR UPDATE OF" in sql.upper() for sql in lock_queries),
                lock_queries,
            )

    def create_and_post(self, source_type, number, date, lines):
        payload = {
            "company": self.company.pk,
            "branch": self.branch.pk,
            "fiscal_year": self.year.pk,
            "entry_number": number,
            "entry_date": date,
            "description": "اختبار ترحيل قيد السنة",
            "source_type": source_type,
            "lines": lines,
        }
        created = self.client.post(
            "/api/accounting/journal-entries/", payload, format="json"
        )
        self.assertEqual(created.status_code, 201, created.content)
        posted = self.client.post(
            f"/api/accounting/journal-entries/{created.data['id']}/post/", {}, format="json"
        )
        self.assertEqual(posted.status_code, 200, posted.content)
        return posted.data

    def test_closing_review_blocks_approved_accrual_installments_not_yet_posted(self):
        from accounting.models import AccrualInstallment, AccrualSchedule

        expense = ChartOfAccount.objects.create(
            company=self.company, code="5100", name_ar="مصروف إيجار",
            nature=ChartOfAccount.Nature.EXPENSE, is_group=False, allow_posting=True,
        )
        prepaid = ChartOfAccount.objects.create(
            company=self.company, code="1200", name_ar="مصروفات مقدمة",
            nature=ChartOfAccount.Nature.ASSET, is_group=False, allow_posting=True,
        )
        schedule = AccrualSchedule.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            kind=AccrualSchedule.Kind.PREPAID_EXPENSE,
            description="تسوية إيجار معتمدة لم تُرحّل",
            start_date="2026-01-01", end_date="2026-03-31",
            total_amount=Decimal("100.00"), debit_account=expense,
            credit_account=prepaid, status=AccrualSchedule.Status.APPROVED,
            created_by=self.admin, approved_by=self.admin,
        )
        AccrualInstallment.objects.create(
            schedule=schedule, fiscal_year=self.year,
            period_start="2026-01-01", period_end="2026-01-31",
            amount=Decimal("34.00"),
        )

        review = self.client.get(
            f"/api/setup/fiscal-years/{self.year.pk}/closing_review/"
        )
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review.data["unposted_accrual_installments"], 1)
        self.assertFalse(review.data["checks"]["no_unposted_accruals"])
        self.assertFalse(review.data["can_close"])
        closed = self.client.post(
            f"/api/setup/fiscal-years/{self.year.pk}/close/", {}, format="json",
        )
        self.assertEqual(closed.status_code, 400, closed.data)
        self.year.refresh_from_db()
        self.assertEqual(self.year.status, FiscalYear.Status.OPEN)

    def test_closing_review_accepts_a_posted_closing_entry_that_clears_pnl(self):
        revenue = ChartOfAccount.objects.create(
            company=self.company, code="4000", name_ar="إيرادات", nature="revenue",
            is_group=False, allow_posting=True,
        )
        expense = ChartOfAccount.objects.create(
            company=self.company, code="5000", name_ar="مصروفات", nature="expense",
            is_group=False, allow_posting=True,
        )
        self.create_and_post("manual", "REV-001", "2026-05-01", [
            {"account": self.asset.pk, "debit": "100.0000", "credit": "0"},
            {"account": revenue.pk, "debit": "0", "credit": "100.0000"},
        ])
        self.create_and_post("manual", "EXP-001", "2026-06-01", [
            {"account": expense.pk, "debit": "40.0000", "credit": "0"},
            {"account": self.asset.pk, "debit": "0", "credit": "40.0000"},
        ])
        self.create_and_post(JournalEntry.Source.CLOSING, "CLS-001", "2026-12-31", [
            {"account": revenue.pk, "debit": "100.0000", "credit": "0"},
            {"account": expense.pk, "debit": "0", "credit": "40.0000"},
            {"account": self.equity.pk, "debit": "0", "credit": "60.0000"},
        ])
        review = self.client.get(
            f"/api/setup/fiscal-years/{self.year.pk}/closing_review/"
        )
        self.assertEqual(review.status_code, 200, review.content)
        self.assertTrue(review.data["can_close"], review.data)
        self.assertEqual(review.data["unclosed_income_statement_accounts"], 0)
        trial_balance = self.client.get(
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}&include_closing=1"
        )
        self.assertEqual(trial_balance.status_code, 200, trial_balance.content)
        self.assertEqual(Decimal(str(trial_balance.data["difference"])), Decimal("0"))
        pnl_rows = [
            row for row in trial_balance.data["accounts"]
            if row["account_id"] in (revenue.pk, expense.pk)
        ]
        self.assertTrue(all(Decimal(str(row["closing_balance"])) == 0 for row in pnl_rows))
        closed = self.client.post(
            f"/api/setup/fiscal-years/{self.year.pk}/close/", {}, format="json"
        )
        self.assertEqual(closed.status_code, 200, closed.content)
        self.year.refresh_from_db()
        self.assertEqual(self.year.status, FiscalYear.Status.CLOSED)

    def test_next_year_opening_must_match_prior_year_balance_sheet(self):
        revenue = ChartOfAccount.objects.create(
            company=self.company, code="4000", name_ar="إيرادات", nature="revenue",
            is_group=False, allow_posting=True,
        )
        next_year = FiscalYear.objects.create(
            company=self.company, name="2027",
            start_date="2027-01-01", end_date="2027-12-31",
        )
        self.create_and_post("manual", "REV-002", "2026-05-01", [
            {"account": self.asset.pk, "debit": "100.0000", "credit": "0"},
            {"account": revenue.pk, "debit": "0", "credit": "100.0000"},
        ])
        self.create_and_post(JournalEntry.Source.CLOSING, "CLS-002", "2026-12-31", [
            {"account": revenue.pk, "debit": "100.0000", "credit": "0"},
            {"account": self.equity.pk, "debit": "0", "credit": "100.0000"},
        ])
        opening = self.client.post(
            "/api/accounting/journal-entries/",
            {
                "company": self.company.pk, "branch": self.branch.pk,
                "fiscal_year": next_year.pk, "entry_number": "OPEN-2027",
                "entry_date": "2027-01-01", "description": "افتتاح السنة الجديدة",
                "source_type": JournalEntry.Source.OPENING,
                "lines": [
                    {"account": self.asset.pk, "debit": "99.0000", "credit": "0"},
                    {"account": self.equity.pk, "debit": "0", "credit": "99.0000"},
                ],
            }, format="json",
        )
        self.assertEqual(opening.status_code, 201, opening.content)
        posted = self.client.post(
            f"/api/accounting/journal-entries/{opening.data['id']}/post/", {}, format="json"
        )
        self.assertEqual(posted.status_code, 200, posted.content)
        review = self.client.get(
            f"/api/setup/fiscal-years/{self.year.pk}/closing_review/"
        )
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review.data["opening_balance_mismatches"], 2)
        self.assertFalse(review.data["can_close"])


    def test_journal_post_audit_records_the_actual_poster_not_the_draft_creator(self):
        created = self.client.post(
            "/api/accounting/journal-entries/",
            self.payload(JournalEntry.Source.MANUAL, "2026-06-15"),
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        entry_id = created.data["id"]

        poster = get_user_model().objects.create_user(
            username="fiscal-journal-poster", password="test-password"
        )
        CompanyMembership.objects.create(
            user=poster, company=self.company, role="accountant", all_branches=True,
        )
        self.client.force_authenticate(poster)
        posted = self.client.post(
            f"/api/accounting/journal-entries/{entry_id}/post/", {}, format="json"
        )
        self.assertEqual(posted.status_code, 200, posted.data)

        event = AuditEvent.objects.get(
            resource="accounting.journal_entry.posted",
            object_id=str(entry_id),
        )
        self.assertEqual(event.actor_id, poster.pk)
        self.assertNotEqual(event.actor_id, self.admin.pk)


    def test_correct_next_year_opening_matches_prior_year_balance_sheet_and_allows_close(self):
        revenue = ChartOfAccount.objects.create(
            company=self.company, code="4000", name_ar="إيرادات", nature="revenue",
            is_group=False, allow_posting=True,
        )
        next_year = FiscalYear.objects.create(
            company=self.company, name="2027",
            start_date="2027-01-01", end_date="2027-12-31",
        )
        self.create_and_post("manual", "REV-OPEN-TEST", "2026-05-01", [
            {"account": self.asset.pk, "debit": "100.0000", "credit": "0"},
            {"account": revenue.pk, "debit": "0", "credit": "100.0000"},
        ])
        self.create_and_post(JournalEntry.Source.CLOSING, "CLS-OPEN-TEST", "2026-12-31", [
            {"account": revenue.pk, "debit": "100.0000", "credit": "0"},
            {"account": self.equity.pk, "debit": "0", "credit": "100.0000"},
        ])
        opening = self.client.post(
            "/api/accounting/journal-entries/",
            {
                "company": self.company.pk, "branch": self.branch.pk,
                "fiscal_year": next_year.pk, "entry_number": "OPEN-MATCH-2027",
                "entry_date": "2027-01-01", "description": "افتتاح مطابق للميزانية",
                "source_type": JournalEntry.Source.OPENING,
                "lines": [
                    {"account": self.asset.pk, "debit": "100.0000", "credit": "0"},
                    {"account": self.equity.pk, "debit": "0", "credit": "100.0000"},
                ],
            }, format="json",
        )
        self.assertEqual(opening.status_code, 201, opening.content)
        posted = self.client.post(
            f"/api/accounting/journal-entries/{opening.data['id']}/post/", {}, format="json"
        )
        self.assertEqual(posted.status_code, 200, posted.content)
        review = self.client.get(
            f"/api/setup/fiscal-years/{self.year.pk}/closing_review/"
        )
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review.data["opening_balance_mismatches"], 0)
        self.assertTrue(review.data["can_close"], review.data)
        closed = self.client.post(
            f"/api/setup/fiscal-years/{self.year.pk}/close/", {}, format="json"
        )
        self.assertEqual(closed.status_code, 200, closed.content)


    def test_three_consecutive_fiscal_years_carry_forward_retained_earnings(self):
        from accounting.models import JournalLine
        from accounting.services import post_journal

        year_2027 = FiscalYear.objects.create(
            company=self.company, name="2027",
            start_date="2027-01-01", end_date="2027-12-31",
        )
        year_2028 = FiscalYear.objects.create(
            company=self.company, name="2028",
            start_date="2028-01-01", end_date="2028-12-31",
        )
        retained = ChartOfAccount.objects.create(
            company=self.company, code="3100", name_ar="الأرباح المحتجزة",
            nature="equity", is_group=False, allow_posting=True,
        )
        revenue = ChartOfAccount.objects.create(
            company=self.company, code="4000", name_ar="الإيرادات",
            nature="revenue", is_group=False, allow_posting=True,
        )
        expense = ChartOfAccount.objects.create(
            company=self.company, code="5000", name_ar="المصروفات",
            nature="expense", is_group=False, allow_posting=True,
        )

        def post(year, number, entry_date, source, rows):
            entry = JournalEntry.objects.create(
                company=self.company, branch=self.branch, fiscal_year=year,
                entry_number=number, entry_date=entry_date,
                description=f"اختبار ترحيل السنوات المالية - {number}",
                source_type=source,
            )
            JournalLine.objects.bulk_create([
                JournalLine(
                    entry=entry, account=account,
                    debit=Decimal(debit), credit=Decimal(credit),
                )
                for account, debit, credit in rows
            ])
            post_journal(entry.pk)
            return entry

        def account_net(year, account):
            totals = JournalLine.objects.filter(
                entry__fiscal_year=year,
                entry__status__in=(JournalEntry.Status.POSTED, JournalEntry.Status.REVERSED),
                account=account,
            ).aggregate(
                debit=Sum("debit"), credit=Sum("credit"),
            )
            return (totals["debit"] or Decimal("0")) - (totals["credit"] or Decimal("0"))

        # 2026: opening 1,000 + profit 300 -> closing cash 1,300, retained earnings 300.
        post(self.year, "FY26-OPEN", "2026-01-01", JournalEntry.Source.OPENING, [
            (self.asset, "1000", "0"), (self.equity, "0", "1000"),
        ])
        post(self.year, "FY26-REV", "2026-06-01", JournalEntry.Source.MANUAL, [
            (self.asset, "500", "0"), (revenue, "0", "500"),
        ])
        post(self.year, "FY26-EXP", "2026-07-01", JournalEntry.Source.MANUAL, [
            (expense, "200", "0"), (self.asset, "0", "200"),
        ])
        post(self.year, "FY26-CLOSE", "2026-12-31", JournalEntry.Source.CLOSING, [
            (revenue, "500", "0"), (expense, "0", "200"), (retained, "0", "300"),
        ])
        post(year_2027, "FY27-OPEN", "2027-01-01", JournalEntry.Source.OPENING, [
            (self.asset, "1300", "0"), (self.equity, "0", "1000"),
            (retained, "0", "300"),
        ])

        # 2027: a 100 loss must reduce retained earnings from 300 to 200.
        post(year_2027, "FY27-REV", "2027-05-01", JournalEntry.Source.MANUAL, [
            (self.asset, "400", "0"), (revenue, "0", "400"),
        ])
        post(year_2027, "FY27-EXP", "2027-08-01", JournalEntry.Source.MANUAL, [
            (expense, "500", "0"), (self.asset, "0", "500"),
        ])
        post(year_2027, "FY27-CLOSE", "2027-12-31", JournalEntry.Source.CLOSING, [
            (revenue, "400", "0"), (retained, "100", "0"), (expense, "0", "500"),
        ])
        post(year_2028, "FY28-OPEN", "2028-01-01", JournalEntry.Source.OPENING, [
            (self.asset, "1200", "0"), (self.equity, "0", "1000"),
            (retained, "0", "200"),
        ])

        # 2028: a 250 profit raises accumulated retained earnings to 450.
        post(year_2028, "FY28-REV", "2028-04-01", JournalEntry.Source.MANUAL, [
            (self.asset, "700", "0"), (revenue, "0", "700"),
        ])
        post(year_2028, "FY28-EXP", "2028-09-01", JournalEntry.Source.MANUAL, [
            (expense, "450", "0"), (self.asset, "0", "450"),
        ])
        post(year_2028, "FY28-CLOSE", "2028-12-31", JournalEntry.Source.CLOSING, [
            (revenue, "700", "0"), (expense, "0", "450"), (retained, "0", "250"),
        ])

        # Closing review must validate both closing journals and next-year openings.
        for year in (self.year, year_2027):
            review = self.client.get(
                f"/api/setup/fiscal-years/{year.pk}/closing_review/"
            )
            self.assertEqual(review.status_code, 200, review.data)
            self.assertEqual(review.data["opening_balance_mismatches"], 0, review.data)
            self.assertTrue(review.data["can_close"], review.data)
            closed = self.client.post(
                f"/api/setup/fiscal-years/{year.pk}/close/", {}, format="json"
            )
            self.assertEqual(closed.status_code, 200, closed.data)

        final_review = self.client.get(
            f"/api/setup/fiscal-years/{year_2028.pk}/closing_review/"
        )
        self.assertEqual(final_review.status_code, 200, final_review.data)
        self.assertTrue(final_review.data["can_close"], final_review.data)
        final_close = self.client.post(
            f"/api/setup/fiscal-years/{year_2028.pk}/close/", {}, format="json"
        )
        self.assertEqual(final_close.status_code, 200, final_close.data)

        # Each year's revenue and expense accounts must be zero after closing.
        for year in (self.year, year_2027, year_2028):
            self.assertEqual(account_net(year, revenue), Decimal("0"))
            self.assertEqual(account_net(year, expense), Decimal("0"))

        # Net profit/loss is retained once, cumulatively: +300, then -100, then +250.
        self.assertEqual(account_net(self.year, self.asset), Decimal("1300"))
        self.assertEqual(account_net(year_2027, self.asset), Decimal("1200"))
        self.assertEqual(account_net(year_2028, self.asset), Decimal("1450"))
        self.assertEqual(account_net(self.year, retained), Decimal("-300"))
        self.assertEqual(account_net(year_2027, retained), Decimal("-200"))
        self.assertEqual(account_net(year_2028, retained), Decimal("-450"))

        # The opening journal in each new year equals the prior year's closing balances.
        opening_2027 = JournalEntry.objects.get(
            fiscal_year=year_2027, source_type=JournalEntry.Source.OPENING,
        )
        opening_2028 = JournalEntry.objects.get(
            fiscal_year=year_2028, source_type=JournalEntry.Source.OPENING,
        )
        self.assertEqual(
            JournalLine.objects.filter(entry=opening_2027, account=retained).aggregate(
                debit=Sum("debit"), credit=Sum("credit"),
            ),
            {"debit": Decimal("0.0000"), "credit": Decimal("300.0000")},
        )
        self.assertEqual(
            JournalLine.objects.filter(entry=opening_2028, account=retained).aggregate(
                debit=Sum("debit"), credit=Sum("credit"),
            ),
            {"debit": Decimal("0.0000"), "credit": Decimal("200.0000")},
        )

        # Income statements continue to show only the current year's result,
        # not the closing journal or accumulated prior-year retained earnings.
        for year, expected_profit in (
            (self.year, Decimal("300.0000")),
            (year_2027, Decimal("-100.0000")),
            (year_2028, Decimal("250.0000")),
        ):
            report = self.client.get(
                "/api/accounting/journal-entries/income-statement/"
                f"?company={self.company.pk}&date_from={year.start_date}&date_to={year.end_date}"
            )
            self.assertEqual(report.status_code, 200, report.data)
            self.assertEqual(Decimal(str(report.data["net_profit"])), expected_profit)


class AccountingReportPostgresProfileTests(APITestCase):
    def test_large_report_scope_uses_bounded_single_worker_postgres_profile(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL-specific report session settings.")
        from accounting.api import _accounting_report_profile, _accounting_report_work_mem

        with CaptureQueriesContext(connection) as captured:
            with _accounting_report_work_mem():
                with connection.cursor() as cursor:
                    cursor.execute("SELECT current_setting('work_mem')")
                    work_mem = cursor.fetchone()[0]
                    cursor.execute("SELECT current_setting('max_parallel_workers_per_gather')")
                    parallel_workers = cursor.fetchone()[0]
                    cursor.execute("SELECT current_setting('jit')")
                    jit = cursor.fetchone()[0]

        expected_work_mem, expected_parallel_workers = _accounting_report_profile()
        self.assertEqual(work_mem, expected_work_mem)
        self.assertEqual(parallel_workers, str(expected_parallel_workers))
        self.assertEqual(jit, "off")
        sql = " ".join(query["sql"] for query in captured.captured_queries).upper()
        self.assertIn("SET LOCAL WORK_MEM", sql)
        self.assertIn("SET LOCAL MAX_PARALLEL_WORKERS_PER_GATHER", sql)
        self.assertIn("SET LOCAL JIT", sql)


class AccountPeriodBalancePostingTests(TransactionTestCase):
    def setUp(self):
        from accounting.models import JournalLine
        from companies.models import Branch, Company, Currency, FiscalYear

        currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="ROLLUP-TEST", name_ar="اختبار التجميع", country="EG",
            activity="commercial", base_currency=currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الفرع الرئيسي"
        )
        self.year = FiscalYear.objects.create(
            company=self.company, name="2026",
            start_date="2026-01-01", end_date="2026-12-31",
        )
        self.admin = get_user_model().objects.create_user(
            username="account-period-balance-admin", password="test-password"
        )
        CompanyMembership.objects.create(
            user=self.admin, company=self.company, role="admin", all_branches=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.debit_account = ChartOfAccount.objects.create(
            company=self.company, code="1000", name_ar="نقدية", nature="asset",
            is_group=False, allow_posting=True,
        )
        self.credit_account = ChartOfAccount.objects.create(
            company=self.company, code="3000", name_ar="حقوق ملكية", nature="equity",
            is_group=False, allow_posting=True,
        )
        self.JournalLine = JournalLine

    def _post(self, number, date, source, reversal_of=None, reverse=False, branch=None, fiscal_year=None):
        from accounting.services import post_journal

        entry = JournalEntry.objects.create(
            company=self.company, branch=branch or self.branch, fiscal_year=fiscal_year or self.year,
            entry_number=number, entry_date=date, description=number,
            source_type=source, reversal_of=reversal_of,
        )
        debit, credit = (
            (self.credit_account, self.debit_account) if reverse
            else (self.debit_account, self.credit_account)
        )
        self.JournalLine.objects.create(
            entry=entry, account=debit, debit="125.0000", credit="0",
        )
        self.JournalLine.objects.create(
            entry=entry, account=credit, debit="0", credit="125.0000",
        )
        return post_journal(entry.pk)

    def test_posting_updates_monthly_rollup_and_keeps_closing_separate(self):
        from accounting.models import AccountPeriodBalance

        self._post("ROLLUP-MANUAL", "2026-03-12", JournalEntry.Source.MANUAL)
        self._post("ROLLUP-CLOSING", "2026-12-31", JournalEntry.Source.CLOSING)
        rows = AccountPeriodBalance.objects.filter(company=self.company)
        self.assertEqual(rows.count(), 4)
        self.assertEqual(
            set(rows.values_list("source_type", flat=True)),
            {JournalEntry.Source.MANUAL, JournalEntry.Source.CLOSING},
        )
        manual_debit = rows.get(
            account=self.debit_account, source_type=JournalEntry.Source.MANUAL
        )
        self.assertEqual(manual_debit.period_start.isoformat(), "2026-03-01")
        self.assertEqual(manual_debit.debit_total, Decimal("125.0000"))
        self.assertEqual(manual_debit.line_count, 1)


    def test_trial_balance_uses_rollups_for_full_months_and_direct_totals_for_boundaries(self):
        self._post("ROLLUP-OPENING", "2026-01-01", JournalEntry.Source.OPENING)
        self._post("ROLLUP-FEB", "2026-02-10", JournalEntry.Source.MANUAL)
        self._post("ROLLUP-MAR", "2026-03-12", JournalEntry.Source.MANUAL)
        self._post("ROLLUP-APR", "2026-04-05", JournalEntry.Source.MANUAL)
        self._post("ROLLUP-CLOSING", "2026-12-31", JournalEntry.Source.CLOSING)
        from accounting.models import AccountPeriodBalanceBuildState
        AccountPeriodBalanceBuildState.objects.create(company=self.company, is_complete=True)

        response = self.client.get(
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-04-15"
        )
        self.assertEqual(response.status_code, 200, response.data)
        debit_row = next(
            row for row in response.data["accounts"]
            if row["account_id"] == self.debit_account.pk
        )
        self.assertEqual(Decimal(str(debit_row["opening_debit"])), Decimal("125.0000"))
        self.assertEqual(Decimal(str(debit_row["debit_total"])), Decimal("375.0000"))
        self.assertEqual(Decimal(str(debit_row["closing_balance"])), Decimal("500.0000"))

        full_year = self.client.get(
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-12-31"
        )
        self.assertEqual(full_year.status_code, 200, full_year.data)
        full_year_debit = next(
            row for row in full_year.data["accounts"]
            if row["account_id"] == self.debit_account.pk
        )
        self.assertEqual(Decimal(str(full_year_debit["debit_total"])), Decimal("375.0000"))


    def test_general_ledger_uses_verified_rollup_for_period_total_and_keeps_detail_pages(self):
        from accounting.models import AccountPeriodBalanceBuildState
        self._post("GL-FEB", "2026-02-10", JournalEntry.Source.MANUAL)
        self._post("GL-MAR", "2026-03-12", JournalEntry.Source.MANUAL)
        self._post("GL-APR", "2026-04-05", JournalEntry.Source.MANUAL)
        AccountPeriodBalanceBuildState.objects.create(company=self.company, is_complete=True)
        result = self.client.get(
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-02-01&date_to=2026-04-30&page=1&page_size=2"
        )
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(result.data["rows"]), 2)
        self.assertEqual(result.data["pagination"]["total_rows"], 3)
        self.assertTrue(result.data["pagination"]["has_next"])
        self.assertEqual(Decimal(str(result.data["closing_balance"])), Decimal("375.0000"))

    def test_general_ledger_full_month_pagination_count_uses_verified_rollup_line_counts(self):
        from django.core.management import call_command
        from accounting.models import AccountPeriodBalanceBuildState

        self._post("GL-COUNT-OPENING", "2026-01-01", JournalEntry.Source.OPENING)
        self._post("GL-COUNT-JAN", "2026-01-12", JournalEntry.Source.MANUAL)
        self._post("GL-COUNT-JUN", "2026-06-10", JournalEntry.Source.MANUAL)
        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )

        url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-01-01&date_to=2026-12-31"
            "&page=1&page_size=1"
        )
        with CaptureQueriesContext(connection) as captured:
            result = self.client.get(url)

        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["pagination"]["total_rows"], 2)
        self.assertEqual(result.data["pagination"]["total_pages"], 2)
        self.assertTrue(any(
            "accounting_accountperiodbalance" in query["sql"].lower()
            and "line_count" in query["sql"].lower()
            for query in captured.captured_queries
        ))
        self.assertFalse(any(
            "count(*)" in query["sql"].lower()
            and "accounting_journalline" in query["sql"].lower()
            for query in captured.captured_queries
        ))

    def test_ledger_pagination_running_balances_and_trial_balance_order_match_after_rollup(self):
        from django.core.management import call_command
        from accounting.models import AccountPeriodBalanceBuildState

        for index in range(3):
            self._post(
                f"GL-PAGE-{index + 1}", "2026-03-12", JournalEntry.Source.MANUAL,
            )

        ledger_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-03-01&date_to=2026-03-31"
            "&page_size=1"
        )
        trial_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            "&date_from=2026-03-01&date_to=2026-03-31"
        )

        direct_pages = []
        for page in (1, 2, 3):
            response = self.client.get(f"{ledger_url}&page={page}")
            self.assertEqual(response.status_code, 200, response.data)
            direct_pages.append(response.data)

        direct_trial = self.client.get(trial_url)
        self.assertEqual(direct_trial.status_code, 200, direct_trial.data)

        expected_numbers = ["GL-PAGE-1", "GL-PAGE-2", "GL-PAGE-3"]
        expected_running = [
            Decimal("125.0000"), Decimal("250.0000"), Decimal("375.0000"),
        ]
        self.assertEqual(
            [page["rows"][0]["entry_number"] for page in direct_pages],
            expected_numbers,
        )
        self.assertEqual(
            [page["rows"][0]["running_balance"] for page in direct_pages],
            expected_running,
        )
        for index, page in enumerate(direct_pages):
            self.assertEqual(page["pagination"]["page"], index + 1)
            self.assertEqual(page["pagination"]["page_size"], 1)
            self.assertEqual(page["pagination"]["total_rows"], 3)
            self.assertEqual(page["pagination"]["total_pages"], 3)
            self.assertEqual(page["pagination"]["has_previous"], index > 0)
            self.assertEqual(page["pagination"]["has_next"], index < 2)
            self.assertEqual(page["closing_balance"], Decimal("375.0000"))

        direct_codes = [row["code"] for row in direct_trial.data["accounts"]]
        self.assertEqual(direct_codes, sorted(direct_codes))
        self.assertEqual(direct_trial.data["debit_total"], Decimal("375.0000"))
        self.assertEqual(direct_trial.data["credit_total"], Decimal("375.0000"))
        self.assertEqual(
            direct_trial.data["closing_debit_credit_difference"], Decimal("0.0000"),
        )

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )

        rollup_pages = []
        for page in (1, 2, 3):
            response = self.client.get(f"{ledger_url}&page={page}")
            self.assertEqual(response.status_code, 200, response.data)
            rollup_pages.append(response.data)
        rollup_trial = self.client.get(trial_url)
        self.assertEqual(rollup_trial.status_code, 200, rollup_trial.data)

        self.assertEqual(rollup_pages, direct_pages)
        self.assertEqual(rollup_trial.data, direct_trial.data)


    def test_general_ledger_partial_start_month_is_preserved_before_monthly_rollups(self):
        from django.core.management import call_command
        from accounting.models import AccountPeriodBalanceBuildState

        self._post("GL-PARTIAL-JAN-15", "2026-01-15", JournalEntry.Source.MANUAL)
        self._post("GL-PARTIAL-JAN-25", "2026-01-25", JournalEntry.Source.MANUAL)
        self._post("GL-PARTIAL-FEB", "2026-02-10", JournalEntry.Source.MANUAL)
        self._post("GL-PARTIAL-MAR", "2026-03-12", JournalEntry.Source.MANUAL)

        ledger_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-01-15&date_to=2026-03-31"
            "&page_size=1&page=4"
        )
        direct_result = self.client.get(ledger_url)
        self.assertEqual(direct_result.status_code, 200, direct_result.data)
        self.assertEqual(direct_result.data["rows"][0]["entry_number"], "GL-PARTIAL-MAR")
        self.assertEqual(direct_result.data["rows"][0]["running_balance"], Decimal("500.0000"))

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )

        rollup_result = self.client.get(ledger_url)
        self.assertEqual(rollup_result.status_code, 200, rollup_result.data)
        self.assertEqual(rollup_result.data, direct_result.data)
        self.assertEqual(rollup_result.data["opening_balance"], Decimal("0.0000"))
        self.assertEqual(rollup_result.data["closing_balance"], Decimal("500.0000"))


    def test_general_ledger_pagination_keeps_opening_balance_across_rollup_pages(self):
        from django.core.management import call_command
        from accounting.models import AccountPeriodBalanceBuildState

        self._post("GL-OPEN-PAGE", "2026-01-01", JournalEntry.Source.OPENING)
        self._post("GL-FEB-PAGE", "2026-02-10", JournalEntry.Source.MANUAL)
        self._post("GL-MAR-PAGE", "2026-03-12", JournalEntry.Source.MANUAL)

        ledger_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-02-01&date_to=2026-03-31"
            "&page_size=1"
        )
        direct_pages = []
        for page in (1, 2):
            result = self.client.get(f"{ledger_url}&page={page}")
            self.assertEqual(result.status_code, 200, result.data)
            direct_pages.append(result.data)

        self.assertEqual(direct_pages[0]["opening_balance"], Decimal("125.0000"))
        self.assertEqual(direct_pages[0]["rows"][0]["running_balance"], Decimal("250.0000"))
        self.assertEqual(direct_pages[1]["rows"][0]["running_balance"], Decimal("375.0000"))
        self.assertEqual(direct_pages[1]["closing_balance"], Decimal("375.0000"))

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )

        rollup_pages = []
        for page in (1, 2):
            result = self.client.get(f"{ledger_url}&page={page}")
            self.assertEqual(result.status_code, 200, result.data)
            rollup_pages.append(result.data)

        self.assertEqual(rollup_pages, direct_pages)


    def test_general_ledger_includes_date_boundaries_and_isolates_selected_account(self):
        from django.core.management import call_command

        self._post("GL-BEFORE-RANGE", "2026-02-09", JournalEntry.Source.MANUAL)
        self._post("GL-ON-START", "2026-02-10", JournalEntry.Source.MANUAL)
        self._post("GL-ON-END", "2026-03-12", JournalEntry.Source.MANUAL)
        self._post("GL-AFTER-RANGE", "2026-03-13", JournalEntry.Source.MANUAL)

        def fetch(account):
            return self.client.get(
                f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
                f"&account={account.pk}&date_from=2026-02-10&date_to=2026-03-12"
            )

        direct_debit = fetch(self.debit_account)
        direct_credit = fetch(self.credit_account)
        self.assertEqual(direct_debit.status_code, 200, direct_debit.data)
        self.assertEqual(direct_credit.status_code, 200, direct_credit.data)

        for result, expected_opening in (
            (direct_debit, Decimal("125.0000")),
            (direct_credit, Decimal("125.0000")),
        ):
            self.assertEqual(result.data["opening_balance"], expected_opening)
            self.assertEqual(result.data["pagination"]["total_rows"], 2)
            self.assertEqual(
                [row["entry_number"] for row in result.data["rows"]],
                ["GL-ON-START", "GL-ON-END"],
            )
            self.assertEqual(result.data["closing_balance"], Decimal("375.0000"))

        self.assertTrue(
            all(row["debit"] > 0 for row in direct_debit.data["rows"])
        )
        self.assertTrue(
            all(row["credit"] > 0 for row in direct_credit.data["rows"])
        )

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertEqual(fetch(self.debit_account).data, direct_debit.data)
        self.assertEqual(fetch(self.credit_account).data, direct_credit.data)


    def test_general_ledger_excludes_closing_entries_by_default_with_verified_rollups(self):
        from accounting.models import AccountPeriodBalanceBuildState

        self._post("GL-CLOSING-MANUAL", "2026-12-10", JournalEntry.Source.MANUAL)
        self._post("GL-CLOSING-YEAR-END", "2026-12-31", JournalEntry.Source.CLOSING)
        AccountPeriodBalanceBuildState.objects.create(company=self.company, is_complete=True)

        base_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-12-01&date_to=2026-12-31"
        )
        default_result = self.client.get(base_url)
        self.assertEqual(default_result.status_code, 200, default_result.data)
        self.assertEqual(default_result.data["pagination"]["total_rows"], 1)
        self.assertEqual(
            Decimal(str(default_result.data["closing_balance"])), Decimal("125.0000"),
        )
        self.assertNotIn(
            JournalEntry.Source.CLOSING,
            [row["source_type"] for row in default_result.data["rows"]],
        )

        inclusive_result = self.client.get(f"{base_url}&include_closing=1")
        self.assertEqual(inclusive_result.status_code, 200, inclusive_result.data)
        self.assertEqual(inclusive_result.data["pagination"]["total_rows"], 2)
        self.assertEqual(
            Decimal(str(inclusive_result.data["closing_balance"])), Decimal("250.0000"),
        )
        self.assertIn(
            JournalEntry.Source.CLOSING,
            [row["source_type"] for row in inclusive_result.data["rows"]],
        )


    def test_general_ledger_branch_filter_scopes_opening_movements_and_closing_balance(self):
        from accounting.models import AccountPeriodBalanceBuildState
        from companies.models import Branch

        second_branch = Branch.objects.create(
            company=self.company, code="SECOND", name_ar="الفرع الثاني",
        )
        self._post(
            "GL-BRANCH-A-OPEN", "2026-01-01", JournalEntry.Source.OPENING,
            branch=self.branch,
        )
        self._post(
            "GL-BRANCH-B-OPEN", "2026-01-01", JournalEntry.Source.OPENING,
            branch=second_branch,
        )
        self._post(
            "GL-BRANCH-A-MOVE", "2026-03-10", JournalEntry.Source.MANUAL,
            branch=self.branch,
        )
        self._post(
            "GL-BRANCH-B-MOVE", "2026-03-11", JournalEntry.Source.MANUAL,
            branch=second_branch,
        )
        AccountPeriodBalanceBuildState.objects.create(company=self.company, is_complete=True)

        base_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-03-01&date_to=2026-03-31"
        )
        all_branches = self.client.get(base_url)
        self.assertEqual(all_branches.status_code, 200, all_branches.data)
        self.assertEqual(
            Decimal(str(all_branches.data["opening_balance"])), Decimal("250.0000"),
        )
        self.assertEqual(
            Decimal(str(all_branches.data["closing_balance"])), Decimal("500.0000"),
        )
        self.assertEqual(all_branches.data["pagination"]["total_rows"], 2)

        selected_branch = self.client.get(f"{base_url}&branch={second_branch.pk}")
        self.assertEqual(selected_branch.status_code, 200, selected_branch.data)
        self.assertEqual(
            Decimal(str(selected_branch.data["opening_balance"])), Decimal("125.0000"),
        )
        self.assertEqual(
            Decimal(str(selected_branch.data["closing_balance"])), Decimal("250.0000"),
        )
        self.assertEqual(selected_branch.data["pagination"]["total_rows"], 1)
        self.assertEqual(
            [row["entry_number"] for row in selected_branch.data["rows"]],
            ["GL-BRANCH-B-MOVE"],
        )


    def test_general_ledger_falls_back_to_direct_totals_until_rollup_is_verified(self):
        self._post("GL-DIRECT-FEB", "2026-02-10", JournalEntry.Source.MANUAL)
        result = self.client.get(
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-02-01&date_to=2026-02-28"
        )
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(Decimal(str(result.data["closing_balance"])), Decimal("125.0000"))

    def test_reversal_is_accumulated_as_a_second_posted_entry(self):
        from accounting.models import AccountPeriodBalance

        original = self._post("ROLLUP-ORIGINAL", "2026-04-10", JournalEntry.Source.MANUAL)
        reversal = self._post(
            "ROLLUP-REVERSAL", "2026-04-20", JournalEntry.Source.MANUAL,
            reversal_of=original, reverse=True,
        )
        original.refresh_from_db()
        self.assertEqual(original.status, JournalEntry.Status.REVERSED)
        self.assertEqual(reversal.status, JournalEntry.Status.POSTED)
        for account in (self.debit_account, self.credit_account):
            row = AccountPeriodBalance.objects.get(
                company=self.company, branch=self.branch, account=account,
                period_start="2026-04-01", source_type=JournalEntry.Source.MANUAL,
            )
            self.assertEqual(row.debit_total, row.credit_total)


    def test_rebuild_requires_verification_before_reports_can_use_rollups(self):
        from django.core.management import call_command
        from accounting.models import AccountPeriodBalance, AccountPeriodBalanceBuildState

        self._post("ROLLUP-REBUILD", "2026-03-12", JournalEntry.Source.MANUAL)
        AccountPeriodBalanceBuildState.objects.update_or_create(
            company=self.company, defaults={"is_complete": True}
        )

        call_command("rebuild_account_period_balances", company=self.company.pk)
        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertFalse(state.is_complete)
        self.assertIsNone(state.verified_at)
        self.assertEqual(AccountPeriodBalance.objects.filter(company=self.company).count(), 2)

        call_command("verify_account_period_balances", company=self.company.pk)
        state.refresh_from_db()
        self.assertTrue(state.is_complete)
        self.assertIsNotNone(state.verified_at)

    def test_rollup_acceptance_matrix_matches_direct_reports_for_branch_boundaries_reversal_and_closing(self):
        from accounting.models import AccountPeriodBalanceBuildState
        from django.core.management import call_command

        other_branch = Branch.objects.create(
            company=self.company, code="BR-OTHER", name_ar="فرع الاختبار الآخر"
        )
        self._post("MATRIX-OPEN", "2026-01-01", JournalEntry.Source.OPENING)
        self._post("MATRIX-BEFORE", "2026-02-10", JournalEntry.Source.MANUAL)
        original = self._post("MATRIX-ORIGINAL", "2026-03-12", JournalEntry.Source.MANUAL)
        self._post(
            "MATRIX-REVERSAL", "2026-04-02", JournalEntry.Source.MANUAL,
            reversal_of=original, reverse=True,
        )
        self._post("MATRIX-APRIL", "2026-04-05", JournalEntry.Source.MANUAL)
        self._post("MATRIX-CLOSING", "2026-12-31", JournalEntry.Source.CLOSING)
        self._post(
            "MATRIX-OTHER-BRANCH", "2026-03-15", JournalEntry.Source.MANUAL,
            branch=other_branch,
        )

        partial_tb_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            f"&branch={self.branch.pk}&date_from=2026-02-15&date_to=2026-04-15"
        )
        direct_tb = self.client.get(partial_tb_url)
        self.assertEqual(direct_tb.status_code, 200, direct_tb.data)

        partial_gl_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&branch={self.branch.pk}"
            "&date_from=2026-02-15&date_to=2026-04-15&page=1&page_size=2"
        )
        direct_gl = self.client.get(partial_gl_url)
        self.assertEqual(direct_gl.status_code, 200, direct_gl.data)

        call_command("rebuild_account_period_balances", company=self.company.pk)
        call_command("verify_account_period_balances", company=self.company.pk)
        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertTrue(state.is_complete)

        rollup_tb = self.client.get(partial_tb_url)
        self.assertEqual(rollup_tb.status_code, 200, rollup_tb.data)
        self.assertEqual(rollup_tb.data, direct_tb.data)

        rollup_gl = self.client.get(partial_gl_url)
        self.assertEqual(rollup_gl.status_code, 200, rollup_gl.data)
        self.assertEqual(rollup_gl.data, direct_gl.data)
        self.assertEqual(rollup_gl.data["pagination"]["total_rows"], 3)

        # Closing journals remain excluded by default and are included only on request.
        full_year_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            f"&branch={self.branch.pk}&date_from=2026-01-01&date_to=2026-12-31"
        )
        AccountPeriodBalanceBuildState.objects.filter(company=self.company).update(
            is_complete=False, verified_at=None
        )
        direct_excluding_closing = self.client.get(full_year_url)
        self.assertEqual(direct_excluding_closing.status_code, 200, direct_excluding_closing.data)

        with_closing_url = full_year_url + "&include_closing=1"
        direct_with_closing = self.client.get(with_closing_url)
        self.assertEqual(direct_with_closing.status_code, 200, direct_with_closing.data)

        call_command("rebuild_account_period_balances", company=self.company.pk)
        call_command("verify_account_period_balances", company=self.company.pk)
        rollup_excluding_closing = self.client.get(full_year_url)
        self.assertEqual(rollup_excluding_closing.data, direct_excluding_closing.data)
        rollup_with_closing = self.client.get(with_closing_url)
        self.assertEqual(rollup_with_closing.status_code, 200, rollup_with_closing.data)
        self.assertEqual(rollup_with_closing.data, direct_with_closing.data)

    def test_general_ledger_closing_balance_matches_trial_balance_for_each_account(self):
        from accounting.models import AccountPeriodBalanceBuildState
        from django.core.management import call_command

        self._post("GL-TB-OPEN", "2026-01-01", JournalEntry.Source.OPENING)
        self._post("GL-TB-MOVE", "2026-06-15", JournalEntry.Source.MANUAL)
        self._post("GL-TB-CLOSING", "2026-12-31", JournalEntry.Source.CLOSING)

        trial_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            f"&branch={self.branch.pk}&date_from=2026-01-01&date_to=2026-12-31"
        )

        def assert_ledger_matches_trial_balance():
            for include_closing in (False, True):
                suffix = "&include_closing=1" if include_closing else ""
                trial = self.client.get(trial_url + suffix)
                self.assertEqual(trial.status_code, 200, trial.data)
                trial_rows = {
                    row["account_id"]: row for row in trial.data["accounts"]
                }
                for account in (self.debit_account, self.credit_account):
                    ledger = self.client.get(
                        f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
                        f"&branch={self.branch.pk}&account={account.pk}"
                        "&date_from=2026-01-01&date_to=2026-12-31&page_size=1"
                        + suffix
                    )
                    self.assertEqual(ledger.status_code, 200, ledger.data)
                    self.assertIn(account.pk, trial_rows)
                    # General ledger displays a natural-sign balance; trial
                    # balance keeps the debit-minus-credit accounting sign.
                    sign = Decimal("1") if account.nature in (
                        ChartOfAccount.Nature.ASSET, ChartOfAccount.Nature.EXPENSE,
                    ) else Decimal("-1")
                    self.assertEqual(
                        Decimal(str(ledger.data["closing_balance"])),
                        Decimal(str(trial_rows[account.pk]["closing_balance"])) * sign,
                        msg=f"Ledger/TB mismatch for {account.code}, include_closing={include_closing}",
                    )
                    if not include_closing:
                        self.assertNotIn(
                            JournalEntry.Source.CLOSING,
                            [row["source_type"] for row in ledger.data["rows"]],
                        )

        assert_ledger_matches_trial_balance()
        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )
        assert_ledger_matches_trial_balance()


    def test_cross_fiscal_year_rollup_range_matches_direct_trial_balance_and_ledger(self):
        from accounting.models import AccountPeriodBalanceBuildState
        from django.core.management import call_command

        next_year = FiscalYear.objects.create(
            company=self.company, name="2027",
            start_date="2027-01-01", end_date="2027-12-31",
        )
        self._post("CROSS-DEC-2026", "2026-12-20", JournalEntry.Source.MANUAL)
        self._post(
            "CROSS-OPEN-2027", "2027-01-01", JournalEntry.Source.OPENING,
            fiscal_year=next_year,
        )
        self._post(
            "CROSS-JAN-2027", "2027-01-15", JournalEntry.Source.MANUAL,
            fiscal_year=next_year,
        )
        self._post(
            "CROSS-FEB-2027", "2027-02-10", JournalEntry.Source.MANUAL,
            fiscal_year=next_year,
        )

        trial_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            f"&branch={self.branch.pk}&date_from=2026-12-15&date_to=2027-02-15"
        )
        ledger_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&branch={self.branch.pk}"
            "&date_from=2026-12-15&date_to=2027-02-15&page=1&page_size=100"
        )
        direct_trial = self.client.get(trial_url)
        direct_ledger = self.client.get(ledger_url)
        self.assertEqual(direct_trial.status_code, 200, direct_trial.data)
        self.assertEqual(direct_ledger.status_code, 200, direct_ledger.data)

        call_command("rebuild_account_period_balances", company=self.company.pk)
        call_command("verify_account_period_balances", company=self.company.pk)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )

        rollup_trial = self.client.get(trial_url)
        rollup_ledger = self.client.get(ledger_url)
        self.assertEqual(rollup_trial.status_code, 200, rollup_trial.data)
        self.assertEqual(rollup_ledger.status_code, 200, rollup_ledger.data)
        self.assertEqual(rollup_trial.data, direct_trial.data)
        self.assertEqual(rollup_ledger.data, direct_ledger.data)

    def test_posting_same_journal_twice_does_not_double_accumulate_rollup(self):
        from accounting.models import AccountPeriodBalance
        from accounting.services import post_journal
        from django.core.exceptions import ValidationError

        entry = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="ROLLUP-IDEMPOTENT", entry_date="2026-05-10",
            description="اختبار منع تكرار الترحيل", source_type=JournalEntry.Source.MANUAL,
        )
        self.JournalLine.objects.create(
            entry=entry, account=self.debit_account, debit="125.0000", credit="0",
        )
        self.JournalLine.objects.create(
            entry=entry, account=self.credit_account, debit="0", credit="125.0000",
        )
        posted = post_journal(entry.pk)
        self.assertEqual(posted.status, JournalEntry.Status.POSTED)
        with self.assertRaises(ValidationError):
            post_journal(entry.pk)
        balance = AccountPeriodBalance.objects.get(
            company=self.company, branch=self.branch, account=self.debit_account,
            period_start="2026-05-01", source_type=JournalEntry.Source.MANUAL,
        )
        self.assertEqual(balance.debit_total, Decimal("125.0000"))

    def test_failed_rollup_verification_keeps_company_rollups_inactive(self):
        from django.core.management import call_command, CommandError
        from accounting.models import AccountPeriodBalance, AccountPeriodBalanceBuildState

        self._post("ROLLUP-CORRUPT", "2026-03-12", JournalEntry.Source.MANUAL)
        call_command("rebuild_account_period_balances", company=self.company.pk)
        call_command("verify_account_period_balances", company=self.company.pk)

        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertTrue(state.is_complete)
        row = AccountPeriodBalance.objects.filter(company=self.company).first()
        row.debit_total += Decimal("1.0000")
        row.save(update_fields=("debit_total",))

        with self.assertRaises(CommandError):
            call_command("verify_account_period_balances", company=self.company.pk)

        state.refresh_from_db()
        self.assertFalse(state.is_complete)
        self.assertIsNone(state.verified_at)

    def test_income_statement_matches_direct_totals_after_verified_rollup(self):
        from accounting.models import AccountPeriodBalanceBuildState, AccountRole
        from accounting.services import post_journal
        from django.core.management import call_command

        revenue = ChartOfAccount.objects.create(
            company=self.company, code="4000", name_ar="إيرادات", nature="revenue",
            is_group=False, allow_posting=True,
        )
        cogs = ChartOfAccount.objects.create(
            company=self.company, code="5000", name_ar="تكلفة المبيعات", nature="expense",
            is_group=False, allow_posting=True,
        )
        operating_expense = ChartOfAccount.objects.create(
            company=self.company, code="5100", name_ar="مصروف تشغيلي", nature="expense",
            is_group=False, allow_posting=True,
        )
        inventory = ChartOfAccount.objects.create(
            company=self.company, code="1200", name_ar="مخزون", nature="asset",
            is_group=False, allow_posting=True,
        )
        AccountRole.objects.create(
            company=self.company, role=AccountRole.Role.COGS, account=cogs,
        )

        sale = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="IS-ROLLUP-SALE", entry_date="2026-03-12",
            description="اختبار قائمة الدخل مع التجميع", source_type=JournalEntry.Source.MANUAL,
        )
        for account, debit, credit in (
            (self.debit_account, "100.0000", "0"),
            (revenue, "0", "100.0000"),
            (cogs, "40.0000", "0"),
            (inventory, "0", "40.0000"),
            (operating_expense, "10.0000", "0"),
            (self.debit_account, "0", "10.0000"),
        ):
            self.JournalLine.objects.create(
                entry=sale, account=account, debit=debit, credit=credit,
            )
        post_journal(sale.pk)

        closing = JournalEntry.objects.create(
            company=self.company, branch=self.branch, fiscal_year=self.year,
            entry_number="IS-ROLLUP-CLOSE", entry_date="2026-12-31",
            description="قيد إقفال لا يظهر في قائمة الدخل", source_type=JournalEntry.Source.CLOSING,
        )
        for account, debit, credit in (
            (revenue, "100.0000", "0"),
            (cogs, "0", "40.0000"),
            (operating_expense, "0", "10.0000"),
            (self.credit_account, "0", "50.0000"),
        ):
            self.JournalLine.objects.create(
                entry=closing, account=account, debit=debit, credit=credit,
            )
        post_journal(closing.pk)

        url = (
            f"/api/accounting/journal-entries/income-statement/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-12-31"
        )
        direct = self.client.get(url)
        self.assertEqual(direct.status_code, 200, direct.data)
        self.assertEqual(direct.data["revenue_total"], Decimal("100.0000"))
        self.assertEqual(direct.data["cost_of_sales_total"], Decimal("40.0000"))
        self.assertEqual(direct.data["expenses_total"], Decimal("10.0000"))
        self.assertEqual(direct.data["net_profit"], Decimal("50.0000"))
        balance_url = (
            f"/api/accounting/journal-entries/balance-sheet/?company={self.company.pk}"
            "&as_of=2026-12-31"
        )
        direct_balance = self.client.get(balance_url)
        self.assertEqual(direct_balance.status_code, 200, direct_balance.data)
        self.assertEqual(direct_balance.data["current_year_profit"], Decimal("0.0000"))
        self.assertEqual(direct_balance.data["difference"], Decimal("0.0000"))

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        self.assertTrue(
            AccountPeriodBalanceBuildState.objects.get(company=self.company).is_complete
        )

        rolled_up = self.client.get(url)
        self.assertEqual(rolled_up.status_code, 200, rolled_up.data)
        self.assertEqual(rolled_up.data, direct.data)
        rolled_up_balance = self.client.get(balance_url)
        self.assertEqual(rolled_up_balance.status_code, 200, rolled_up_balance.data)
        self.assertEqual(rolled_up_balance.data, direct_balance.data)


    def test_complete_first_month_uses_verified_rollups_for_trial_balance_and_general_ledger(self):
        from django.core.management import call_command
        from accounting.models import AccountPeriodBalanceBuildState

        self._post("JAN-ROLLUP-01", "2026-01-05", JournalEntry.Source.MANUAL)
        self._post("JAN-ROLLUP-02", "2026-01-20", JournalEntry.Source.MANUAL)

        trial_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-01-31"
        )
        ledger_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}&date_from=2026-01-01&date_to=2026-01-31"
            "&page=1&page_size=50"
        )
        direct_trial = self.client.get(trial_url)
        direct_ledger = self.client.get(ledger_url)
        self.assertEqual(direct_trial.status_code, 200, direct_trial.data)
        self.assertEqual(direct_ledger.status_code, 200, direct_ledger.data)

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertTrue(state.is_complete)
        self.assertIsNotNone(state.verified_at)

        with CaptureQueriesContext(connection) as trial_queries:
            rolled_trial = self.client.get(trial_url)
        with CaptureQueriesContext(connection) as ledger_queries:
            rolled_ledger = self.client.get(ledger_url)

        self.assertEqual(rolled_trial.status_code, 200, rolled_trial.data)
        self.assertEqual(rolled_ledger.status_code, 200, rolled_ledger.data)
        self.assertEqual(rolled_trial.data, direct_trial.data)
        self.assertEqual(rolled_ledger.data, direct_ledger.data)
        self.assertTrue(
            any("accounting_accountperiodbalance" in query["sql"].lower() for query in trial_queries),
            "Trial balance did not read the verified January rollup.",
        )
        self.assertTrue(
            any("accounting_accountperiodbalance" in query["sql"].lower() for query in ledger_queries),
            "General ledger did not read the verified January rollup.",
        )

    def test_partial_month_income_statement_and_balance_sheet_match_direct_after_rollup(self):
        from accounting.models import AccountPeriodBalanceBuildState, AccountRole
        from accounting.services import post_journal
        from django.core.management import call_command

        revenue = ChartOfAccount.objects.create(
            company=self.company, code="4100", name_ar="إيراد اختبار الفترات", nature="revenue",
            is_group=False, allow_posting=True,
        )
        cogs = ChartOfAccount.objects.create(
            company=self.company, code="5100", name_ar="تكلفة اختبار الفترات", nature="expense",
            is_group=False, allow_posting=True,
        )
        operating_expense = ChartOfAccount.objects.create(
            company=self.company, code="5200", name_ar="مصروف اختبار الفترات", nature="expense",
            is_group=False, allow_posting=True,
        )
        AccountRole.objects.create(
            company=self.company, role=AccountRole.Role.COGS, account=cogs,
        )

        def post_lines(number, entry_date, lines, source=JournalEntry.Source.MANUAL):
            entry = JournalEntry.objects.create(
                company=self.company, branch=self.branch, fiscal_year=self.year,
                entry_number=number, entry_date=entry_date, description=number,
                source_type=source,
            )
            for account, debit, credit in lines:
                self.JournalLine.objects.create(
                    entry=entry, account=account, debit=debit, credit=credit,
                )
            return post_journal(entry.pk)

        post_lines(
            "PARTIAL-OPENING", "2026-01-01",
            [(self.debit_account, "1000.0000", "0"), (self.credit_account, "0", "1000.0000")],
            source=JournalEntry.Source.OPENING,
        )
        for number, entry_date, revenue_amount, cogs_amount, expense_amount in (
            ("PARTIAL-BEFORE", "2026-02-10", "100.0000", "10.0000", "5.0000"),
            ("PARTIAL-START", "2026-02-20", "200.0000", "20.0000", "15.0000"),
            ("PARTIAL-MIDDLE", "2026-03-15", "300.0000", "30.0000", "25.0000"),
            ("PARTIAL-END", "2026-04-15", "400.0000", "40.0000", "35.0000"),
            ("PARTIAL-AFTER", "2026-04-16", "500.0000", "50.0000", "45.0000"),
        ):
            post_lines(number, entry_date, [
                (self.debit_account, revenue_amount, "0"),
                (revenue, "0", revenue_amount),
                (cogs, cogs_amount, "0"),
                (self.debit_account, "0", cogs_amount),
                (operating_expense, expense_amount, "0"),
                (self.debit_account, "0", expense_amount),
            ])

        income_url = (
            f"/api/accounting/journal-entries/income-statement/?company={self.company.pk}"
            "&date_from=2026-02-15&date_to=2026-04-15"
        )
        balance_url = (
            f"/api/accounting/journal-entries/balance-sheet/?company={self.company.pk}"
            "&as_of=2026-03-15"
        )
        direct_income = self.client.get(income_url)
        direct_balance = self.client.get(balance_url)
        self.assertEqual(direct_income.status_code, 200, direct_income.data)
        self.assertEqual(direct_balance.status_code, 200, direct_balance.data)
        self.assertEqual(direct_income.data["revenue_total"], Decimal("900.0000"))
        self.assertEqual(direct_income.data["cost_of_sales_total"], Decimal("90.0000"))
        self.assertEqual(direct_income.data["expenses_total"], Decimal("75.0000"))
        self.assertEqual(direct_income.data["net_profit"], Decimal("735.0000"))
        self.assertEqual(direct_balance.data["current_year_profit"], Decimal("495.0000"))
        self.assertEqual(direct_balance.data["difference"], Decimal("0.0000"))

        call_command("rebuild_account_period_balances", company=self.company.pk, verbosity=0)
        call_command("verify_account_period_balances", company=self.company.pk, verbosity=0)
        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertTrue(state.is_complete)
        self.assertIsNotNone(state.verified_at)

        rolled_income = self.client.get(income_url)
        rolled_balance = self.client.get(balance_url)
        self.assertEqual(rolled_income.status_code, 200, rolled_income.data)
        self.assertEqual(rolled_balance.status_code, 200, rolled_balance.data)
        self.assertEqual(rolled_income.data, direct_income.data)
        self.assertEqual(rolled_balance.data, direct_balance.data)

