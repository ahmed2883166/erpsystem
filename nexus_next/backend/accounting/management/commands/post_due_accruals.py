from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounting.accruals import post_accrual_installment
from accounting.models import AccrualInstallment, AccrualSchedule


class Command(BaseCommand):
    help = "Post approved accrual installments whose recognition period has ended."

    def add_arguments(self, parser):
        parser.add_argument("--as-of", dest="as_of", help="ISO date override for controlled testing.")
        parser.add_argument("--company", type=int, help="Limit processing to one company.")

    def handle(self, *args, **options):
        try:
            as_of = date.fromisoformat(options["as_of"]) if options.get("as_of") else timezone.localdate()
        except ValueError as exc:
            raise CommandError("--as-of must use YYYY-MM-DD.") from exc

        due_ids = AccrualInstallment.objects.filter(
            schedule__status=AccrualSchedule.Status.APPROVED,
            schedule__branch__is_active=True,
            fiscal_year__status="open",
            journal_entry__isnull=True,
            period_end__lte=as_of,
        )
        if options.get("company"):
            due_ids = due_ids.filter(schedule__company_id=options["company"])
        installment_ids = list(due_ids.order_by("period_end", "pk").values_list("pk", flat=True))

        posted = 0
        skipped = 0
        failures = []
        for installment_id in installment_ids:
            try:
                with transaction.atomic():
                    installment = AccrualInstallment.objects.select_for_update().select_related(
                        "fiscal_year"
                    ).get(pk=installment_id)
                    schedule = AccrualSchedule.objects.select_for_update().select_related(
                        "company", "branch", "debit_account", "credit_account",
                        "cost_center", "approved_by", "created_by",
                    ).get(pk=installment.schedule_id)
                    if (
                        schedule.status != AccrualSchedule.Status.APPROVED
                        or installment.journal_entry_id
                        or installment.period_end > as_of
                    ):
                        skipped += 1
                        continue
                    actor = schedule.approved_by or schedule.created_by
                    post_accrual_installment(schedule, installment, actor=actor)
                    posted += 1
            except (ValidationError, DjangoValidationError) as exc:
                detail = getattr(exc, "detail", None) or getattr(exc, "messages", None) or str(exc)
                failures.append(f"Installment {installment_id}: {detail}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Due accrual processing finished for {as_of}: posted={posted}, skipped={skipped}, failed={len(failures)}."
            )
        )
        for failure in failures:
            self.stderr.write(self.style.ERROR(failure))
        if failures:
            raise CommandError("Some due accrual installments were not posted; review the errors above.")
