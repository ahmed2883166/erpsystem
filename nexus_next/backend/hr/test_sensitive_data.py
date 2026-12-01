from types import SimpleNamespace

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.core.management import call_command
from django.test import TestCase, override_settings

from companies.models import Branch, Company, CompanyMembership, Currency
from hr.api import EmployeeSensitiveSearchFilter
from hr.models import Employee
from hr.security import decrypt_sensitive_value, encrypt_sensitive_value, sensitive_value_hash
from hr.serializers import EmployeeSerializer


class EmployeeSensitiveDataTests(TestCase):
    def setUp(self):
        self.encryption_key = Fernet.generate_key().decode("ascii")
        self.settings_override = override_settings(
            FIELD_ENCRYPTION_KEY=self.encryption_key,
            FIELD_HASH_KEY="test-only-hmac-key-with-enough-entropy",
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)

        currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"}
        )[0]
        company = Company.objects.create(
            code="SENSITIVE-TEST", name_ar="شركة اختبار حماية البيانات",
            country="EG", activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="HQ", name_ar="المركز الرئيسي", is_head_office=True,
        )
        User = get_user_model()
        self.employee_user = User.objects.create_user(
            username="sensitive_employee", password="test-password",
        )
        self.manager_user = User.objects.create_user(
            username="sensitive_manager", password="test-password",
        )
        self.outsider_user = User.objects.create_user(
            username="sensitive_outsider", password="test-password",
        )
        self.employee = Employee.objects.create(
            company=company, branch=branch, user=self.employee_user,
            code="SENSITIVE-001", full_name_ar="موظف اختبار",
            hire_date="2026-01-01", currency=currency,
            national_id="29001011234567",
            insurance_number="INS-123456",
            bank_account="EG123456789",
        )
        self.manager_profile = Employee.objects.create(
            company=company, branch=branch, user=self.manager_user,
            code="SENSITIVE-MANAGER", full_name_ar="المدير المباشر",
            hire_date="2020-01-01", currency=currency,
        )
        self.employee.manager = self.manager_profile
        self.employee.save(update_fields=("manager", "national_id_hash", "insurance_number_hash", "bank_account_hash", "updated_at"))

    def test_sensitive_values_are_ciphertext_in_database_and_plaintext_in_model(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT national_id, insurance_number, bank_account FROM hr_employee WHERE id = %s",
                [self.employee.pk],
            )
            stored = cursor.fetchone()

        self.assertTrue(all(value.startswith("enc:v1:") for value in stored))
        self.assertNotIn("29001011234567", stored[0])
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.national_id, "29001011234567")
        self.assertEqual(self.employee.insurance_number, "INS-123456")
        self.assertEqual(self.employee.bank_account, "EG123456789")
        self.assertEqual(self.employee.national_id_hash, sensitive_value_hash("29001011234567"))
        self.assertEqual(self.employee.insurance_number_hash, sensitive_value_hash("INS-123456"))
        self.assertEqual(self.employee.bank_account_hash, sensitive_value_hash("EG123456789"))


    def test_field_multifernet_encrypts_with_primary_and_decrypts_previous_keys(self):
        primary = Fernet.generate_key().decode("ascii")
        previous = Fernet.generate_key().decode("ascii")
        with override_settings(FIELD_ENCRYPTION_KEYS=[primary, previous], FIELD_ENCRYPTION_KEY=""):
            encrypted = encrypt_sensitive_value("NATIONAL-IDENTIFIER")
            token = encrypted.removeprefix("enc:v1:")
            self.assertEqual(
                Fernet(primary.encode("ascii")).decrypt(token.encode("ascii")),
                b"NATIONAL-IDENTIFIER",
            )
            old_token = Fernet(previous.encode("ascii")).encrypt(b"OLD-IDENTIFIER").decode("ascii")
            self.assertEqual(decrypt_sensitive_value("enc:v1:" + old_token), "OLD-IDENTIFIER")


    def test_rotate_encryption_keys_reencrypts_employee_fields_with_primary_key(self):
        new_field_key = Fernet.generate_key().decode("ascii")
        old_mfa_key = Fernet.generate_key().decode("ascii")
        new_mfa_key = Fernet.generate_key().decode("ascii")
        with override_settings(
            FIELD_ENCRYPTION_KEYS=[new_field_key, self.encryption_key],
            FIELD_ENCRYPTION_KEY=self.encryption_key,
            MFA_ENCRYPTION_KEYS=[new_mfa_key, old_mfa_key],
            MFA_ENCRYPTION_KEY=old_mfa_key,
        ):
            call_command("rotate_encryption_keys", batch_size=100)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT national_id, insurance_number, bank_account FROM hr_employee WHERE id = %s",
                    [self.employee.pk],
                )
                stored = cursor.fetchone()
            decrypted = [
                Fernet(new_field_key.encode("ascii")).decrypt(value.removeprefix("enc:v1:").encode("ascii")).decode("utf-8")
                for value in stored
            ]
            self.assertEqual(decrypted, ["29001011234567", "INS-123456", "EG123456789"])
            self.employee.refresh_from_db()
            self.assertEqual(self.employee.national_id_hash, sensitive_value_hash("29001011234567"))

    def test_employee_search_matches_encrypted_identifiers_by_hmac(self):
        request = SimpleNamespace(query_params={"search": "29001011234567"})
        view = SimpleNamespace(search_fields=("code", "full_name_ar", "phone"))
        results = EmployeeSensitiveSearchFilter().filter_queryset(
            request, Employee.objects.all(), view,
        )
        self.assertEqual(list(results.values_list("pk", flat=True)), [self.employee.pk])

    def test_sensitive_values_hidden_from_users_without_permission(self):
        data = EmployeeSerializer(
            self.employee, context={"request": SimpleNamespace(user=self.outsider_user)}
        ).data
        self.assertEqual(data["national_id"], "••••••••")
        self.assertEqual(data["insurance_number"], "••••••••")
        self.assertNotIn("bank_account", data)

    def test_masked_values_cannot_overwrite_identifiers_on_unauthorized_update(self):
        CompanyMembership.objects.create(
            user=self.outsider_user, company=self.employee.company,
            role=CompanyMembership.Role.VIEWER, all_branches=True,
        )
        serializer = EmployeeSerializer(
            self.employee,
            data={
                "national_id": "••••••••",
                "insurance_number": "••••••••",
                "bank_account": "••••••••",
            },
            partial=True,
            context={"request": SimpleNamespace(user=self.outsider_user)},
        )
        self.assertTrue(serializer.fields["national_id"].read_only)
        self.assertTrue(serializer.fields["insurance_number"].read_only)
        self.assertTrue(serializer.fields["bank_account"].read_only)
        self.assertTrue(serializer.is_valid(), serializer.errors)
        serializer.save()
        self.employee.refresh_from_db()
        self.assertEqual(self.employee.national_id, "29001011234567")
        self.assertEqual(self.employee.insurance_number, "INS-123456")
        self.assertEqual(self.employee.bank_account, "EG123456789")

    def test_employee_can_view_own_sensitive_values(self):
        data = EmployeeSerializer(
            self.employee, context={"request": SimpleNamespace(user=self.employee_user)}
        ).data
        self.assertEqual(data["national_id"], "29001011234567")
        self.assertEqual(data["insurance_number"], "INS-123456")
        self.assertEqual(data["bank_account"], "EG123456789")

    def test_assigned_line_manager_can_view_direct_report_sensitive_values(self):
        data = EmployeeSerializer(
            self.employee, context={"request": SimpleNamespace(user=self.manager_user)}
        ).data
        self.assertEqual(data["national_id"], "29001011234567")
        self.assertEqual(data["insurance_number"], "INS-123456")
        self.assertEqual(data["bank_account"], "EG123456789")

    def test_explicit_sensitive_data_permission_allows_manager_to_view(self):
        permission = Permission.objects.get(
            content_type__app_label="hr", codename="view_sensitive_employee_data",
        )
        self.outsider_user.user_permissions.add(permission)
        data = EmployeeSerializer(
            self.employee, context={"request": SimpleNamespace(user=self.outsider_user)}
        ).data
        self.assertEqual(data["national_id"], "29001011234567")
        self.assertEqual(data["insurance_number"], "INS-123456")
        self.assertEqual(data["bank_account"], "EG123456789")
