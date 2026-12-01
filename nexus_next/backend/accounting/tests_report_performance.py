import os
import statistics
import time
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from accounting.models import (
    AccountPeriodBalanceBuildState,
    ChartOfAccount,
    JournalEntry,
    JournalLine,
)
from companies.models import Branch, Company, CompanyMembership, Currency, FiscalYear


class AccountingReports500KPerformanceTests(TransactionTestCase):
    """Compare direct ledger aggregation with verified monthly rollups on 500k lines."""

    reset_sequences = True
    total_lines = 500_000
    entry_batch_size = 5_000
    repetitions = 3

    def setUp(self):
        currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="ACC500K",
            name_ar="شركة اختبار أداء التقارير",
            country="EG",
            activity="commercial",
            base_currency=currency,
        )
        self.branch = Branch.objects.create(
            company=self.company,
            code="B500K",
            name_ar="الفرع الرئيسي",
            is_head_office=True,
        )
        self.year = FiscalYear.objects.create(
            company=self.company,
            name="2026",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
        )
        self.user = get_user_model().objects.create_user(
            username="accounting-reports-500k",
            password="benchmark-only-password",
        )
        CompanyMembership.objects.create(
            user=self.user,
            company=self.company,
            role="admin",
            all_branches=True,
        )
        self.debit_account = ChartOfAccount.objects.create(
            company=self.company,
            code="1000",
            name_ar="نقدية اختبار الأداء",
            nature="asset",
            is_group=False,
            allow_posting=True,
        )
        self.credit_account = ChartOfAccount.objects.create(
            company=self.company,
            code="3000",
            name_ar="حقوق ملكية اختبار الأداء",
            nature="equity",
            is_group=False,
            allow_posting=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.concurrent_users = [self.user]
        for index in range(1, 30):
            concurrent_user = get_user_model().objects.create_user(
                username=f"accounting-reports-500k-concurrent-{index}",
                password="benchmark-only-password",
            )
            CompanyMembership.objects.create(
                user=concurrent_user, company=self.company, role="admin", all_branches=True,
            )
            self.concurrent_users.append(concurrent_user)
        self.assertEqual(len(self.concurrent_users), 30)
        self._create_journal_lines()

        self.journal_list_url = (
            f"/api/accounting/journal-entries/?company={self.company.pk}&page_size=50"
        )
        self.journal_summary_url = (
            f"/api/accounting/journal-entries/summary/?company={self.company.pk}"
        )
        self.trial_balance_url = (
            f"/api/accounting/journal-entries/trial-balance/?company={self.company.pk}"
            "&date_from=2026-01-01&date_to=2026-12-31"
        )
        self.general_ledger_url = (
            f"/api/accounting/journal-entries/general-ledger/?company={self.company.pk}"
            f"&account={self.debit_account.pk}"
            "&date_from=2026-01-01&date_to=2026-12-31&page=1&page_size=50"
        )

    def _create_journal_lines(self):
        total_entries = self.total_lines // 2
        if self.total_lines % 2:
            raise AssertionError("The benchmark requires an even journal-line count.")

        posted_at = timezone.now()
        for start in range(0, total_entries, self.entry_batch_size):
            stop = min(start + self.entry_batch_size, total_entries)
            entries = JournalEntry.objects.bulk_create(
                [
                    JournalEntry(
                        company=self.company,
                        branch=self.branch,
                        fiscal_year=self.year,
                        entry_number=f"ACC500K-{index:08d}",
                        entry_date=date(2026, 2, 15),
                        description="500k accounting report benchmark",
                        source_type=JournalEntry.Source.MANUAL,
                        status=JournalEntry.Status.POSTED,
                        created_by=self.user,
                        posted_at=posted_at,
                    )
                    for index in range(start, stop)
                ],
                batch_size=self.entry_batch_size,
            )
            lines = []
            for entry in entries:
                lines.append(
                    JournalLine(
                        entry=entry,
                        account=self.debit_account,
                        debit=Decimal("10.0000"),
                        credit=Decimal("0.0000"),
                    )
                )
                lines.append(
                    JournalLine(
                        entry=entry,
                        account=self.credit_account,
                        debit=Decimal("0.0000"),
                        credit=Decimal("10.0000"),
                    )
                )
            JournalLine.objects.bulk_create(lines, batch_size=self.entry_batch_size * 2)

    def _request_once(self, url):
        with CaptureQueriesContext(connection) as captured:
            started = time.perf_counter()
            result = self.client.get(url)
            elapsed = time.perf_counter() - started
        self.assertEqual(result.status_code, 200, result.data)
        return elapsed, result.data, len(captured)

    def _median_measurement(self, url, verified):
        AccountPeriodBalanceBuildState.objects.update_or_create(
            company=self.company,
            defaults={"is_complete": verified},
        )
        # Warm the same endpoint before recording repeated measurements.
        _, expected, _ = self._request_once(url)
        timings = []
        query_counts = []
        for _ in range(self.repetitions):
            elapsed, data, query_count = self._request_once(url)
            self.assertEqual(data, expected)
            timings.append(elapsed)
            query_counts.append(query_count)
        return statistics.median(timings), expected, statistics.median(query_counts)


    def _diagnose_general_ledger_queries(self):
        """Print EXPLAIN ANALYZE for the slowest SELECTs in one verified GL request."""
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get(self.general_ledger_url)
        self.assertEqual(response.status_code, 200, response.data)
        slowest = sorted(
            (
                query for query in captured.captured_queries
                if query["sql"].lstrip().upper().startswith("SELECT")
            ),
            key=lambda query: float(query["time"]),
            reverse=True,
        )[:5]
        print("GENERAL_LEDGER_QUERY_DIAGNOSTICS", flush=True)
        with connection.cursor() as cursor:
            for index, query in enumerate(slowest, start=1):
                print(
                    f"GL_QUERY_{index} duration_s={float(query['time']):.4f} "
                    f"sql={query['sql'][:1800]}",
                    flush=True,
                )
                cursor.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + query["sql"])
                print(
                    "\\n".join(row[0] for row in cursor.fetchall()),
                    flush=True,
                )

    def _concurrent_measurement(self, url, verified, expected_payload):
        """Run three simultaneous thirty-user bursts and validate every response."""
        AccountPeriodBalanceBuildState.objects.update_or_create(
            company=self.company,
            defaults={"is_complete": verified},
        )
        request_latencies = []
        burst_latencies = []
        for _ in range(self.repetitions):
            barrier = threading.Barrier(len(self.concurrent_users))

            def request_as(user, current_barrier=barrier):
                close_old_connections()
                try:
                    client = APIClient()
                    client.force_authenticate(user)
                    current_barrier.wait(timeout=30)
                    started = time.perf_counter()
                    response = client.get(url)
                    elapsed = time.perf_counter() - started
                    return response.status_code, response.data, elapsed
                finally:
                    close_old_connections()

            burst_started = time.perf_counter()
            with ThreadPoolExecutor(max_workers=len(self.concurrent_users)) as executor:
                results = list(executor.map(request_as, self.concurrent_users))
            burst_latencies.append(time.perf_counter() - burst_started)
            for status_code, payload, elapsed in results:
                self.assertEqual(status_code, 200, payload)
                self.assertEqual(payload, expected_payload)
                request_latencies.append(elapsed)

        ordered = sorted(request_latencies)
        p95_index = min(len(ordered) - 1, int(len(ordered) * 0.95))
        return {
            "request_median_s": statistics.median(request_latencies),
            "request_p95_s": ordered[p95_index],
            "burst_median_s": statistics.median(burst_latencies),
        }

    @unittest.skipUnless(
        os.getenv("RUN_ACCOUNTING_REPORT_500K_BENCHMARK") == "1",
        "Set RUN_ACCOUNTING_REPORT_500K_BENCHMARK=1 to run the 500k accounting report benchmark.",
    )
    def test_trial_balance_and_general_ledger_match_and_benchmark_500k_lines(self):
        journal_list_time, journal_list_payload, journal_list_queries = self._median_measurement(
            self.journal_list_url, verified=False
        )
        journal_summary_time, journal_summary_payload, journal_summary_queries = self._median_measurement(
            self.journal_summary_url, verified=False
        )
        self.assertNotIn("count", journal_list_payload)
        self.assertEqual(len(journal_list_payload["results"]), min(50, self.total_lines // 2))
        self.assertIsNotNone(journal_list_payload["next"])
        self.assertIsNone(journal_list_payload["previous"])
        self.assertEqual(journal_summary_payload["total"], self.total_lines // 2)

        direct_tb_time, direct_tb, direct_tb_queries = self._median_measurement(
            self.trial_balance_url, verified=False
        )
        direct_gl_time, direct_gl, direct_gl_queries = self._median_measurement(
            self.general_ledger_url, verified=False
        )

        # Build and verify the rollup from the exact same 500k-line ledger.
        call_command("rebuild_account_period_balances", company=self.company.pk)
        call_command("verify_account_period_balances", company=self.company.pk)
        state = AccountPeriodBalanceBuildState.objects.get(company=self.company)
        self.assertTrue(state.is_complete)
        self.assertIsNotNone(state.verified_at)

        rollup_tb_time, rollup_tb, rollup_tb_queries = self._median_measurement(
            self.trial_balance_url, verified=True
        )
        rollup_gl_time, rollup_gl, rollup_gl_queries = self._median_measurement(
            self.general_ledger_url, verified=True
        )
        if os.getenv("RUN_ACCOUNTING_REPORT_500K_QUERY_DIAGNOSTICS") == "1":
            self._diagnose_general_ledger_queries()

        # The API payloads must remain byte-for-byte equivalent at the data level.
        self.assertEqual(direct_tb, rollup_tb)
        self.assertEqual(direct_gl, rollup_gl)

        # Thirty independently authenticated users hit each report at the same time.
        journal_list_concurrent = self._concurrent_measurement(
            self.journal_list_url, verified=True, expected_payload=journal_list_payload
        )
        journal_summary_concurrent = self._concurrent_measurement(
            self.journal_summary_url, verified=True, expected_payload=journal_summary_payload
        )
        direct_tb_concurrent = self._concurrent_measurement(
            self.trial_balance_url, verified=False, expected_payload=direct_tb
        )
        rollup_tb_concurrent = self._concurrent_measurement(
            self.trial_balance_url, verified=True, expected_payload=rollup_tb
        )
        direct_gl_concurrent = self._concurrent_measurement(
            self.general_ledger_url, verified=False, expected_payload=direct_gl
        )
        rollup_gl_concurrent = self._concurrent_measurement(
            self.general_ledger_url, verified=True, expected_payload=rollup_gl
        )
        self.assertEqual(
            Decimal(str(direct_gl["closing_balance"])),
            Decimal("2500000.0000"),
        )
        self.assertEqual(direct_gl["pagination"]["total_rows"], self.total_lines // 2)

        self.assertLess(
            rollup_tb_time,
            direct_tb_time,
            "Verified monthly rollups did not improve trial-balance response time.",
        )
        self.assertLess(
            rollup_gl_time,
            direct_gl_time,
            "Verified monthly rollups did not improve general-ledger response time.",
        )

        print(
            "ACCOUNTING_REPORT_500K_BENCHMARK "
            f"lines={self.total_lines} entries={self.total_lines // 2} "
            f"database={connection.vendor} repetitions={self.repetitions} "
            f"trial_balance_direct_median_s={direct_tb_time:.4f} "
            f"trial_balance_rollup_median_s={rollup_tb_time:.4f} "
            f"trial_balance_speedup={direct_tb_time / rollup_tb_time:.2f}x "
            f"trial_balance_queries_direct={direct_tb_queries} "
            f"trial_balance_queries_rollup={rollup_tb_queries} "
            f"general_ledger_direct_median_s={direct_gl_time:.4f} "
            f"general_ledger_rollup_median_s={rollup_gl_time:.4f} "
            f"general_ledger_speedup={direct_gl_time / rollup_gl_time:.2f}x "
            f"general_ledger_queries_direct={direct_gl_queries} "
            f"general_ledger_queries_rollup={rollup_gl_queries} "
            f"journal_list_median_s={journal_list_time:.4f} "
            f"journal_list_queries={journal_list_queries} "
            f"journal_list_concurrent_request_median_s={journal_list_concurrent['request_median_s']:.4f} "
            f"journal_list_concurrent_request_p95_s={journal_list_concurrent['request_p95_s']:.4f} "
            f"journal_summary_median_s={journal_summary_time:.4f} "
            f"journal_summary_queries={journal_summary_queries} "
            f"journal_summary_concurrent_request_median_s={journal_summary_concurrent['request_median_s']:.4f} "
            f"journal_summary_concurrent_request_p95_s={journal_summary_concurrent['request_p95_s']:.4f} "
            f"concurrent_users={len(self.concurrent_users)} "
            f"tb_concurrent_direct_request_median_s={direct_tb_concurrent['request_median_s']:.4f} "
            f"tb_concurrent_direct_request_p95_s={direct_tb_concurrent['request_p95_s']:.4f} "
            f"tb_concurrent_direct_burst_median_s={direct_tb_concurrent['burst_median_s']:.4f} "
            f"tb_concurrent_rollup_request_median_s={rollup_tb_concurrent['request_median_s']:.4f} "
            f"tb_concurrent_rollup_request_p95_s={rollup_tb_concurrent['request_p95_s']:.4f} "
            f"tb_concurrent_rollup_burst_median_s={rollup_tb_concurrent['burst_median_s']:.4f} "
            f"gl_concurrent_direct_request_median_s={direct_gl_concurrent['request_median_s']:.4f} "
            f"gl_concurrent_direct_request_p95_s={direct_gl_concurrent['request_p95_s']:.4f} "
            f"gl_concurrent_direct_burst_median_s={direct_gl_concurrent['burst_median_s']:.4f} "
            f"gl_concurrent_rollup_request_median_s={rollup_gl_concurrent['request_median_s']:.4f} "
            f"gl_concurrent_rollup_request_p95_s={rollup_gl_concurrent['request_p95_s']:.4f} "
            f"gl_concurrent_rollup_burst_median_s={rollup_gl_concurrent['burst_median_s']:.4f}",
            flush=True,
        )
