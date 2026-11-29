import os
import unittest
from datetime import date

from django.core.management import call_command
from django.db import connection

from accounting.models import AccountPeriodBalanceBuildState
from accounting.tests_report_performance import AccountingReports500KPerformanceTests


@unittest.skipUnless(
    os.getenv("RUN_ACCOUNTING_REPORT_MEDIUM_BENCHMARK") == "1",
    "Set RUN_ACCOUNTING_REPORT_MEDIUM_BENCHMARK=1 to run the isolated 50k-line benchmark.",
)
class AccountingReportsMediumPerformanceTests(AccountingReports500KPerformanceTests):
    """Compare direct and verified-rollup paths on an isolated 50k-line ledger."""

    total_lines = 50_000
    entry_batch_size = 2_500
    repetitions = 3

    def test_five_accounting_reports_match_and_benchmark_medium_dataset(self):
        company = self.company.pk
        date_from = "2026-01-01"
        date_to = "2026-12-31"
        endpoints = {
            "trial_balance": self.trial_balance_url,
            "general_ledger": self.general_ledger_url,
            "income_statement": (
                f"/api/accounting/journal-entries/income-statement/?company={company}"
                f"&date_from={date_from}&date_to={date_to}"
            ),
            "balance_sheet": (
                f"/api/accounting/journal-entries/balance-sheet/?company={company}"
                "&as_of=2026-12-31"
            ),
            "indirect_cash_flow": (
                f"/api/accounting/journal-entries/indirect-cash-flow/?company={company}"
                f"&date_from={date_from}&date_to={date_to}"
            ),
        }

        direct = {}
        direct_times = {}
        direct_queries = {}
        for name, url in endpoints.items():
            elapsed, payload, queries = self._median_measurement(url, verified=False)
            direct[name] = payload
            direct_times[name] = elapsed
            direct_queries[name] = queries

        call_command("rebuild_account_period_balances", company=company)
        call_command("verify_account_period_balances", company=company)
        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertTrue(state.is_complete)
        self.assertIsNotNone(state.verified_at)

        rollup = {}
        rollup_times = {}
        rollup_queries = {}
        for name, url in endpoints.items():
            elapsed, payload, queries = self._median_measurement(url, verified=True)
            rollup[name] = payload
            rollup_times[name] = elapsed
            rollup_queries[name] = queries
            self.assertEqual(
                direct[name],
                payload,
                f"{name} differs between direct ledger and verified rollup paths",
            )

        self.assertEqual(direct["general_ledger"]["pagination"]["total_rows"], self.total_lines // 2)
        print(
            "ACCOUNTING_REPORT_MEDIUM_BENCHMARK "
            f"lines={self.total_lines} entries={self.total_lines // 2} "
            f"database={connection.vendor} repetitions={self.repetitions}"
        )
        for name in endpoints:
            old = direct_times[name]
            new = rollup_times[name]
            speedup = old / new if new else float("inf")
            print(
                f"REPORT={name} direct_median_s={old:.6f} "
                f"rollup_median_s={new:.6f} speedup={speedup:.2f}x "
                f"direct_queries={direct_queries[name]} rollup_queries={rollup_queries[name]}"
            )
