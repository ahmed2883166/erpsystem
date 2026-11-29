import hashlib
import hmac

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import migrations, models

from hr.fields import EncryptedCharField


PREFIX = "enc:v1:"


def encrypt_existing_employee_data(apps, schema_editor):
    Employee = apps.get_model("hr", "Employee")
    encryption_key = getattr(settings, "FIELD_ENCRYPTION_KEY", "")
    hash_key = getattr(settings, "FIELD_HASH_KEY", "")
    if not encryption_key or not hash_key:
        if Employee.objects.exclude(national_id="").exists() or Employee.objects.exclude(insurance_number="").exists() or Employee.objects.exclude(bank_account="").exists():
            raise ImproperlyConfigured(
                "Set FIELD_ENCRYPTION_KEY and FIELD_HASH_KEY before migrating existing employee-sensitive data."
            )
        return
    try:
        fernet = Fernet(encryption_key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY must be a valid Fernet key.") from exc

    def protect(value):
        value = str(value or "")
        if not value:
            return "", ""
        if value.startswith(PREFIX):
            raise ImproperlyConfigured("Unexpected pre-encrypted value found before employee data migration.")
        ciphertext = PREFIX + fernet.encrypt(value.encode("utf-8")).decode("ascii")
        normalized = value.strip().upper()
        digest = hmac.new(hash_key.encode("utf-8"), normalized.encode("utf-8"), hashlib.sha256).hexdigest()
        return ciphertext, digest

    for employee in Employee.objects.all().iterator(chunk_size=500):
        national_id, national_hash = protect(employee.national_id)
        insurance_number, insurance_hash = protect(employee.insurance_number)
        bank_account, bank_hash = protect(employee.bank_account)
        Employee.objects.filter(pk=employee.pk).update(
            national_id=national_id,
            national_id_hash=national_hash,
            insurance_number=insurance_number,
            insurance_number_hash=insurance_hash,
            bank_account=bank_account,
            bank_account_hash=bank_hash,
        )


def decrypt_existing_employee_data(apps, schema_editor):
    Employee = apps.get_model("hr", "Employee")
    encryption_key = getattr(settings, "FIELD_ENCRYPTION_KEY", "")
    if not encryption_key:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is required to reverse employee data encryption.")
    fernet = Fernet(encryption_key.encode("ascii"))
    for employee in Employee.objects.all().iterator(chunk_size=500):
        def restore(value):
            if not value:
                return ""
            if not str(value).startswith(PREFIX):
                return value
            token = str(value)[len(PREFIX):]
            return fernet.decrypt(token.encode("ascii")).decode("utf-8")
        Employee.objects.filter(pk=employee.pk).update(
            national_id=restore(employee.national_id),
            insurance_number=restore(employee.insurance_number),
            bank_account=restore(employee.bank_account),
            national_id_hash="",
            insurance_number_hash="",
            bank_account_hash="",
        )


class Migration(migrations.Migration):
    dependencies = [("hr", "0011_employee_loan_disbursement")]

    operations = [
        migrations.AddField("employee", "national_id_hash", models.CharField(blank=True, db_index=True, default="", editable=False, max_length=64)),
        migrations.AddField("employee", "insurance_number_hash", models.CharField(blank=True, db_index=True, editable=False, max_length=64)),
        migrations.AddField("employee", "bank_account_hash", models.CharField(blank=True, db_index=True, editable=False, max_length=64)),
        migrations.AlterField("employee", "national_id", models.CharField(blank=True, max_length=512)),
        migrations.AlterField("employee", "insurance_number", models.CharField(blank=True, max_length=512)),
        migrations.AlterField("employee", "bank_account", models.CharField(blank=True, max_length=512)),
        migrations.RunPython(encrypt_existing_employee_data, decrypt_existing_employee_data),
        migrations.AlterField("employee", "national_id", field=EncryptedCharField(blank=True, max_length=512)),
        migrations.AlterField("employee", "insurance_number", field=EncryptedCharField(blank=True, max_length=512)),
        migrations.AlterField("employee", "bank_account", field=EncryptedCharField(blank=True, max_length=512)),
        migrations.AlterModelOptions(
            name="employee",
            options={
                "ordering": ("code",),
                "permissions": [("view_sensitive_employee_data", "Can view full sensitive employee identifiers")],
            },
        ),
    ]
