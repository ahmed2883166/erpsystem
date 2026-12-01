from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.mfa import _fernet as mfa_fernet
from hr.models import Employee
from hr.security import _fernet as field_fernet


class Command(BaseCommand):
    help = "Re-encrypt existing MFA and employee-sensitive values with the first configured Fernet key."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=500)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        batch_size = options["batch_size"]
        if batch_size < 1 or batch_size > 5000:
            raise CommandError("--batch-size must be between 1 and 5000.")

        try:
            mfa_cipher = mfa_fernet()
            field_fernet()
            mfa_count = self._rotate_user_secrets(mfa_cipher, batch_size, options["dry_run"])
            field_count = self._rotate_employee_fields(batch_size, options["dry_run"])
        except Exception as exc:
            raise CommandError(
                "Key rotation stopped. Keep every old and new key configured; "
                f"correct the issue and rerun the command. Details: {exc}"
            ) from exc

        action = "Would re-encrypt" if options["dry_run"] else "Re-encrypted"
        self.stdout.write(self.style.SUCCESS(
            f"{action} {mfa_count} MFA secret(s) and {field_count} employee field(s)."
        ))
        if options["dry_run"]:
            self.stdout.write("Dry run only; no database values were changed.")

    @staticmethod
    def _rotate_user_secrets(cipher, batch_size, dry_run):
        User = get_user_model()
        last_pk = 0
        rotated = 0
        while True:
            rows = list(
                User.objects.filter(pk__gt=last_pk)
                .order_by("pk")
                .values_list("pk", "totp_secret_encrypted", "totp_pending_secret_encrypted")[:batch_size]
            )
            if not rows:
                break
            with transaction.atomic():
                for user_id, secret, pending in rows:
                    updates = {}
                    if secret:
                        updates["totp_secret_encrypted"] = cipher.rotate(secret.encode("ascii")).decode("ascii")
                    if pending:
                        updates["totp_pending_secret_encrypted"] = cipher.rotate(pending.encode("ascii")).decode("ascii")
                    if updates:
                        rotated += len(updates)
                        if not dry_run:
                            User.objects.filter(pk=user_id).update(**updates)
            last_pk = rows[-1][0]
        return rotated

    @staticmethod
    def _rotate_employee_fields(batch_size, dry_run):
        last_pk = 0
        rotated = 0
        fields = ("national_id", "insurance_number", "bank_account")
        while True:
            rows = list(
                Employee.objects.filter(pk__gt=last_pk)
                .order_by("pk")
                .values_list("pk", *fields)[:batch_size]
            )
            if not rows:
                break
            with transaction.atomic():
                for row in rows:
                    employee_id, *values = row
                    updates = {field: value for field, value in zip(fields, values, strict=True) if value}
                    if updates:
                        rotated += len(updates)
                        if not dry_run:
                            # QuerySet.update still runs EncryptedCharField.get_prep_value,
                            # so plaintext is immediately re-encrypted with the primary key.
                            Employee.objects.filter(pk=employee_id).update(**updates)
            last_pk = rows[-1][0]
        return rotated
