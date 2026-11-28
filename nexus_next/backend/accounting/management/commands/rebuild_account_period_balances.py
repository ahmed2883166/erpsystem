from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.db.models import Sum
from django.db.models.functions import TruncMonth

from accounting.models import AccountPeriodBalance, AccountPeriodBalanceBuildState, JournalEntry, JournalLine


class Command(BaseCommand):
    help = (
        "Rebuild monthly account rollups from posted/reversed journals. "
        "Run while journal posting is paused."
    )

    def add_arguments(self, parser):
        parser.add_argument("--company", type=int, help="Rebuild one company only.")

    def handle(self, *args, **options):
        company_id = options["company"]
        if not connection_vendor_is_supported():
            raise CommandError("Monthly rollup rebuild requires PostgreSQL or SQLite.")
        with transaction.atomic():
            balances = AccountPeriodBalance.objects.all()
            lines = JournalLine.objects.filter(
                entry__status__in=(JournalEntry.Status.POSTED, JournalEntry.Status.REVERSED)
            )
            if company_id:
                balances = balances.filter(company_id=company_id)
                lines = lines.filter(entry__company_id=company_id)
            if company_id:
                state, _ = AccountPeriodBalanceBuildState.objects.get_or_create(company_id=company_id)
                state.is_complete = False
                state.verified_at = None
                state.save(update_fields=("is_complete", "verified_at"))
            else:
                AccountPeriodBalanceBuildState.objects.update(is_complete=False, verified_at=None)
            deleted, _ = balances.delete()
            grouped = (
                lines.order_by()
                .annotate(period_start=TruncMonth("entry__entry_date"))
                .values(
                    "entry__company_id", "entry__branch_id", "account_id",
                    "period_start", "entry__source_type",
                )
                .annotate(debit_total=Sum("debit"), credit_total=Sum("credit"))
                .iterator(chunk_size=1000)
            )
            batch = []
            created = 0
            for row in grouped:
                batch.append(AccountPeriodBalance(
                    company_id=row["entry__company_id"],
                    branch_id=row["entry__branch_id"],
                    account_id=row["account_id"],
                    period_start=row["period_start"],
                    source_type=row["entry__source_type"],
                    debit_total=row["debit_total"] or 0,
                    credit_total=row["credit_total"] or 0,
                ))
                if len(batch) >= 1000:
                    AccountPeriodBalance.objects.bulk_create(batch, batch_size=1000)
                    created += len(batch)
                    batch.clear()
            if batch:
                AccountPeriodBalance.objects.bulk_create(batch, batch_size=1000)
                created += len(batch)
            if company_id:
                AccountPeriodBalanceBuildState.objects.update_or_create(
                    company_id=company_id,
                    defaults={"is_complete": True, "verified_at": timezone.now()},
                )
            else:
                from companies.models import Company
                for company in Company.objects.iterator(chunk_size=500):
                    AccountPeriodBalanceBuildState.objects.update_or_create(
                        company=company,
                        defaults={"is_complete": True, "verified_at": timezone.now()},
                    )
        self.stdout.write(self.style.SUCCESS(
            f"Rebuilt {created} monthly balance rows; removed {deleted} previous rows."
        ))


def connection_vendor_is_supported():
    from django.db import connection
    return connection.vendor in {"postgresql", "sqlite"}
