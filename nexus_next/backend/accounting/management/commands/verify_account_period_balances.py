from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from accounting.models import AccountPeriodBalance, AccountPeriodBalanceBuildState, JournalEntry, JournalLine
from accounting.services import acquire_company_rollup_lock
from companies.models import Company


class Command(BaseCommand):
    help = "Compare every monthly rollup bucket with a direct aggregation of posted/reversed journal lines."

    def add_arguments(self, parser):
        parser.add_argument("--company", type=int, help="Verify one company only.")
        parser.add_argument("--limit", type=int, default=20, help="Maximum mismatches to print.")

    def handle(self, *args, **options):
        company_id = options["company"]
        company_ids = [company_id] if company_id else list(
            Company.objects.order_by("pk").values_list("pk", flat=True)
        )
        # Disable rollup reads before waiting for the exclusive maintenance lock.
        # If verification hits an unexpected database error, reports still fall back.
        if company_id:
            AccountPeriodBalanceBuildState.objects.update_or_create(
                company_id=company_id,
                defaults={"is_complete": False, "verified_at": None},
            )
        else:
            AccountPeriodBalanceBuildState.objects.update(is_complete=False, verified_at=None)

        with transaction.atomic():
            for locked_company_id in company_ids:
                acquire_company_rollup_lock(locked_company_id, shared=False)
            mismatch_count = self._verify_locked(company_id, options)
        # Commit the inactive state before reporting a mismatch; otherwise the
        # exception would roll back the safety flag and leave bad rollups active.
        if mismatch_count:
            raise CommandError(f"Rollup verification failed: {mismatch_count} mismatched buckets.")

    def _verify_locked(self, company_id, options):
        direct = JournalLine.objects.filter(
            entry__status__in=(JournalEntry.Status.POSTED, JournalEntry.Status.REVERSED)
        )
        stored = AccountPeriodBalance.objects.all()
        if company_id:
            direct = direct.filter(entry__company_id=company_id)
            stored = stored.filter(company_id=company_id)
        if company_id:
            AccountPeriodBalanceBuildState.objects.update_or_create(company_id=company_id, defaults={"is_complete": False, "verified_at": None})
        else:
            AccountPeriodBalanceBuildState.objects.update(is_complete=False, verified_at=None)
        expected = {}
        rows = (
            direct.order_by()
            .annotate(period_start=TruncMonth("entry__entry_date"))
            .values(
                "entry__company_id", "entry__branch_id", "account_id",
                "period_start", "entry__source_type",
            )
            .annotate(debit_total=Sum("debit"), credit_total=Sum("credit"), line_count=Count("pk"))
            .iterator(chunk_size=2000)
        )
        for row in rows:
            key = (
                row["entry__company_id"], row["entry__branch_id"], row["account_id"],
                row["period_start"], row["entry__source_type"],
            )
            expected[key] = (row["debit_total"] or 0, row["credit_total"] or 0, row["line_count"])

        actual = {}
        for row in stored.iterator(chunk_size=2000):
            key = (row.company_id, row.branch_id, row.account_id, row.period_start, row.source_type)
            actual[key] = (row.debit_total, row.credit_total, row.line_count)

        mismatches = []
        for key in expected.keys() | actual.keys():
            expected_amounts = expected.get(key, (0, 0, 0))
            actual_amounts = actual.get(key, (0, 0, 0))
            if expected_amounts != actual_amounts:
                mismatches.append((key, expected_amounts, actual_amounts))
        if mismatches:
            for key, expected_amounts, actual_amounts in mismatches[:options["limit"]]:
                self.stdout.write(
                    f"MISMATCH {key}: direct={expected_amounts}, rollup={actual_amounts}"
                )
            return len(mismatches)
        if company_id:
            AccountPeriodBalanceBuildState.objects.update_or_create(
                company_id=company_id,
                defaults={"is_complete": True, "verified_at": timezone.now()},
            )
        else:
            for company in Company.objects.iterator(chunk_size=500):
                AccountPeriodBalanceBuildState.objects.update_or_create(
                    company=company,
                    defaults={"is_complete": True, "verified_at": timezone.now()},
                )
        self.stdout.write(self.style.SUCCESS(
            f"Rollup verified: {len(expected)} monthly buckets match direct ledger aggregation exactly."
        ))
        return 0
