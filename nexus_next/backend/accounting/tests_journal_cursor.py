from concurrent.futures import ThreadPoolExecutor
from datetime import date
import threading
import time
from urllib.parse import urlsplit

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from accounts.models import User
from companies.models import Branch, Company, CompanyMembership, Currency, FiscalYear
from accounting.api import _get_or_compute_journal_summary, _invalidate_journal_summary
from accounting.models import JournalEntry


class JournalEntryKeysetPaginationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        currency = Currency.objects.create(
            code="KSP",
            name_ar="عملة اختبار",
            name_en="Test Currency",
            symbol="KSP",
            decimal_places=2,
        )
        cls.company = Company.objects.create(
            code="KSP-CO",
            name_ar="شركة اختبار الترقيم",
            name_en="Cursor Test Company",
            country="EG",
            activity="commercial",
            base_currency=currency,
        )
        cls.branch = Branch.objects.create(
            company=cls.company,
            code="HQ",
            name_ar="الرئيسي",
            is_head_office=True,
        )
        cls.fiscal_year = FiscalYear.objects.create(
            company=cls.company,
            name="2026",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
        )
        cls.user = User.objects.create_user(
            username="journal-keyset-user",
            password="test-password",
        )
        CompanyMembership.objects.create(
            user=cls.user,
            company=cls.company,
            role="accountant",
            all_branches=True,
        )
        cls.peer_user = User.objects.create_user(
            username="journal-keyset-peer",
            password="test-password",
        )
        CompanyMembership.objects.create(
            user=cls.peer_user,
            company=cls.company,
            role="accountant",
            all_branches=True,
        )

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        cache.clear()

    def create_entry(self, number):
        return JournalEntry.objects.create(
            company=self.company,
            branch=self.branch,
            fiscal_year=self.fiscal_year,
            entry_number=f"CURSOR-{number:03d}",
            entry_date=date(2026, 1, 1),
            description=f"قيد اختبار {number}",
        )

    @staticmethod
    def request_url(absolute_url):
        parsed = urlsplit(absolute_url)
        return f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path

    def test_journal_list_uses_composite_keyset_without_count_or_duplicates(self):
        for number in range(205):
            self.create_entry(number)

        with CaptureQueriesContext(connection) as captured:
            first = self.client.get(
                "/api/accounting/journal-entries/",
                {"company": self.company.pk, "page_size": 100},
            )
        self.assertEqual(first.status_code, 200, first.content)
        self.assertNotIn("count", first.data)
        self.assertEqual(len(first.data["results"]), 100)
        self.assertIsNone(first.data["previous"])
        self.assertIsNotNone(first.data["next"])
        self.assertFalse(
            any(
                "COUNT(" in query["sql"].upper()
                and "ACCOUNTING_JOURNALENTRY" in query["sql"].upper()
                for query in captured.captured_queries
            ),
            "Journal list must not issue a total-row COUNT query.",
        )

        first_ids = [row["id"] for row in first.data["results"]]
        second = self.client.get(self.request_url(first.data["next"]))
        self.assertEqual(second.status_code, 200, second.content)
        second_ids = [row["id"] for row in second.data["results"]]
        self.assertEqual(len(second_ids), 100)
        self.assertIsNotNone(second.data["next"])
        self.assertIsNotNone(second.data["previous"])

        third = self.client.get(self.request_url(second.data["next"]))
        self.assertEqual(third.status_code, 200, third.content)
        third_ids = [row["id"] for row in third.data["results"]]
        self.assertEqual(len(third_ids), 5)
        self.assertIsNone(third.data["next"])
        self.assertIsNotNone(third.data["previous"])

        all_ids = first_ids + second_ids + third_ids
        self.assertEqual(len(all_ids), 205)
        self.assertEqual(len(set(all_ids)), 205)
        self.assertEqual(set(all_ids), set(
            JournalEntry.objects.filter(company=self.company).values_list("id", flat=True)
        ))

        previous_to_second = self.client.get(self.request_url(third.data["previous"]))
        self.assertEqual(previous_to_second.status_code, 200, previous_to_second.content)
        self.assertEqual(
            [row["id"] for row in previous_to_second.data["results"]],
            second_ids,
        )
        previous_to_first = self.client.get(
            self.request_url(previous_to_second.data["previous"])
        )
        self.assertEqual(previous_to_first.status_code, 200, previous_to_first.content)
        self.assertEqual(
            [row["id"] for row in previous_to_first.data["results"]],
            first_ids,
        )

    def test_journal_summary_uses_shared_cache_and_invalidates_after_write(self):
        self.create_entry(1)
        url = f"/api/accounting/journal-entries/summary/?company={self.company.pk}"
        first = self.client.get(url)
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.data["total"], 1)

        with CaptureQueriesContext(connection) as captured:
            cached = self.client.get(url)
        self.assertEqual(cached.data, first.data)
        self.assertFalse(
            any(
                "COUNT(" in query["sql"].upper()
                and "ACCOUNTING_JOURNALENTRY" in query["sql"].upper()
                for query in captured.captured_queries
            ),
            "Repeated journal summary should use the shared cache.",
        )

        peer_client = APIClient()
        peer_client.force_authenticate(user=self.peer_user)
        with CaptureQueriesContext(connection) as peer_queries:
            peer_cached = peer_client.get(url)
        self.assertEqual(peer_cached.data, first.data)
        self.assertFalse(
            any(
                "COUNT(" in query["sql"].upper()
                and "ACCOUNTING_JOURNALENTRY" in query["sql"].upper()
                for query in peer_queries.captured_queries
            ),
            "Users with the same company/branch scope should share summary cache entries.",
        )

        self.create_entry(2)
        _invalidate_journal_summary(self.company.pk)
        refreshed = self.client.get(url)
        self.assertEqual(refreshed.data["total"], 2)
        peer_refreshed = peer_client.get(url)
        self.assertEqual(peer_refreshed.data["total"], 2)

    @override_settings(CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "journal-summary-concurrency-test",
        }
    }, REDIS_URL="")
    def test_locmem_summary_cache_miss_is_single_flight_within_process(self):
        cache.clear()
        worker_count = 8
        start = threading.Barrier(worker_count)
        aggregate_calls = []
        aggregate_guard = threading.Lock()
        expected = {"total": 12, "drafts": 2, "posted": 10}

        def slow_aggregate(_queryset):
            with aggregate_guard:
                aggregate_calls.append(True)
            time.sleep(0.15)
            return expected

        def request_summary():
            start.wait(timeout=5)
            return _get_or_compute_journal_summary("journal-summary:locmem-concurrency", object())

        from unittest.mock import patch
        with patch("accounting.api._aggregate_journal_summary", side_effect=slow_aggregate):
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                results = list(executor.map(lambda _index: request_summary(), range(worker_count)))

        self.assertEqual(results, [expected] * worker_count)
        self.assertEqual(
            len(aggregate_calls), 1,
            "Concurrent LocMemCache misses in one process must share one aggregate computation.",
        )
