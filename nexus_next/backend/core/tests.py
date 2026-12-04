import json

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from companies.models import Company, CompanyMembership, Currency, PlatformOwner

class CacheBackendConfigurationTests(TestCase):
    def test_offline_cache_avoids_database_cache_unique_key_races(self):
        if settings.REDIS_URL:
            self.skipTest("Redis provides the shared cache backend when configured.")
        self.assertEqual(
            settings.CACHES["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )


class HealthEndpointTests(TestCase):
    def test_health_reports_database_connection(self):
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["service"], "nexus-api")
        self.assertEqual(response.json()["database"], "ok")


class SessionAuthenticationTests(TestCase):
    def test_repeated_failed_logins_lock_the_account(self):
        user = get_user_model().objects.create_user(
            username="locked-session-user", password="correct-test-password",
        )
        client = Client(enforce_csrf_checks=True)
        client.get("/api/csrf/")
        csrf = client.cookies["csrftoken"].value
        for _ in range(5):
            failed = client.post(
                "/api/auth/login/",
                data=json.dumps({"username": user.username, "password": "wrong-password"}),
                content_type="application/json", HTTP_X_CSRFTOKEN=csrf,
            )
            self.assertIn(failed.status_code, (401, 403, 429), failed.content)
        locked = client.post(
            "/api/auth/login/",
            data=json.dumps({"username": user.username, "password": "correct-test-password"}),
            content_type="application/json", HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertIn(locked.status_code, (403, 429), locked.content)

    def test_login_and_logout_require_csrf_and_manage_session(self):
        user = get_user_model().objects.create_user(
            username="session-user", password="strong-test-password",
        )
        client = Client(enforce_csrf_checks=True)
        client.get("/api/csrf/")
        csrf = client.cookies["csrftoken"].value

        missing_csrf = client.post(
            "/api/auth/login/",
            data=json.dumps({"username": user.username, "password": "strong-test-password"}),
            content_type="application/json",
        )
        self.assertEqual(missing_csrf.status_code, 403)

        logged_in = client.post(
            "/api/auth/login/",
            data=json.dumps({"username": user.username, "password": "strong-test-password"}),
            content_type="application/json", HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(logged_in.status_code, 200, logged_in.json())
        self.assertTrue(logged_in.json()["authenticated"])
        self.assertTrue(client.get("/api/auth/session/").json()["authenticated"])

        csrf = client.cookies["csrftoken"].value
        logged_out = client.post(
            "/api/auth/logout/", data="{}", content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(logged_out.status_code, 200, logged_out.json())
        self.assertFalse(client.get("/api/auth/session/").json()["authenticated"])


class UserThemePreferenceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="theme-user", password="strong-theme-password",
        )
        self.client.force_login(self.user)

    def test_theme_preference_is_saved_on_the_authenticated_user(self):
        response = self.client.patch(
            "/api/auth/preferences/",
            data=json.dumps({"theme_preference": "dark"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.theme_preference, "dark")
        self.assertEqual(response.json()["theme_preference"], "dark")

    def test_invalid_theme_preference_is_rejected(self):
        response = self.client.patch(
            "/api/auth/preferences/",
            data=json.dumps({"theme_preference": "company-wide-dark"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.theme_preference, "system")

    def test_theme_preference_is_returned_in_the_current_session(self):
        response = self.client.get("/api/auth/session/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["theme_preference"], "system")


    def test_theme_preference_is_isolated_between_users(self):
        other_user = get_user_model().objects.create_user(
            username="another-theme-user", password="strong-theme-password",
        )
        response = self.client.patch(
            "/api/auth/preferences/",
            data=json.dumps({"theme_preference": "dark"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        other_user.refresh_from_db()
        self.assertEqual(self.user.theme_preference, "dark")
        self.assertEqual(other_user.theme_preference, "system")

    def test_theme_preference_requires_an_authenticated_user(self):
        self.client.logout()
        response = self.client.patch(
            "/api/auth/preferences/",
            data=json.dumps({"theme_preference": "dark"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 401)


class PlatformOwnerSessionTests(TestCase):
    def test_session_identifies_platform_owner_without_granting_company_membership(self):
        user = get_user_model().objects.create_user(
            username="platform-owner-session", password="strong-owner-password",
        )
        PlatformOwner.objects.create(user=user)
        self.client.force_login(user)
        response = self.client.get("/api/auth/session/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["user"]["is_platform_owner"])
        self.assertFalse(response.json()["user"]["is_superuser"])

    def test_inactive_platform_owner_is_not_identified_as_owner(self):
        user = get_user_model().objects.create_user(
            username="inactive-platform-owner", password="strong-owner-password",
        )
        PlatformOwner.objects.create(user=user)
        user.is_active = False
        user.save(update_fields=["is_active"])
        from companies.access import is_platform_owner
        self.assertFalse(is_platform_owner(user))

    def test_platform_owner_superuser_is_blocked_from_django_admin(self):
        user = get_user_model().objects.create_user(
            username="platform-owner-admin-block", password="strong-owner-password",
            is_staff=True, is_superuser=True,
        )
        PlatformOwner.objects.create(user=user)
        self.client.force_login(user)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)



class TotpLoginSecurityTests(TestCase):
    MFA_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="

    def setUp(self):
        self.settings_override = override_settings(MFA_ENCRYPTION_KEY=self.MFA_KEY)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.user = get_user_model().objects.create_user(
            username="mfa-accountant", password="strong-mfa-password",
        )
        currency = Currency.objects.create(code="EGP", name_ar="جنيه")
        company = Company.objects.create(
            code="MFA-CO", name_ar="شركة اختبار MFA", country="EG",
            activity="commercial", base_currency=currency,
        )
        CompanyMembership.objects.create(
            user=self.user, company=company,
            role=CompanyMembership.Role.ACCOUNTANT,
        )

    def _login(self, enable_mfa=True):
        return self.client.post(
            "/api/auth/login/",
            data=json.dumps({
                "username": self.user.username,
                "password": "strong-mfa-password",
                "enable_mfa": enable_mfa,
            }),
            content_type="application/json",
        )

    @staticmethod
    def _code(secret, counter):
        import base64
        import hashlib
        import hmac
        import struct
        key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
        digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
        return f"{number:06d}"

    def test_accountant_must_enroll_in_mfa_before_a_session_is_created(self):
        response = self._login(enable_mfa=False)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["mfa_required"])
        self.assertTrue(response.json()["enrollment_required"])
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)
        self.assertTrue(self.user.totp_pending_secret_encrypted)

    def test_company_administrators_and_managers_are_required_to_use_mfa(self):
        from core.mfa import requires_mfa

        membership = CompanyMembership.objects.get(user=self.user)
        membership.all_branches = True
        membership.save(update_fields=("all_branches",))
        for role in (
            CompanyMembership.Role.ADMIN,
            CompanyMembership.Role.ACCOUNTANT,
            CompanyMembership.Role.HR_MANAGER,
            CompanyMembership.Role.PURCHASING_MANAGER,
            CompanyMembership.Role.SALES_MANAGER,
            CompanyMembership.Role.WAREHOUSE_MANAGER,
        ):
            with self.subTest(role=role):
                membership.role = role
                membership.save(update_fields=("role",))
                self.assertTrue(requires_mfa(self.user))

    def test_viewer_can_login_without_enabling_optional_mfa(self):
        membership = CompanyMembership.objects.get(user=self.user)
        membership.role = CompanyMembership.Role.VIEWER
        membership.save(update_fields=("role",))
        response = self._login(enable_mfa=False)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["authenticated"])
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)
        self.assertFalse(self.user.totp_pending_secret_encrypted)

    def test_accountant_can_choose_to_enroll_in_optional_mfa_at_login(self):
        response = self._login(enable_mfa=True)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["mfa_required"])
        self.assertTrue(response.json()["enrollment_required"])
        self.assertTrue(response.json()["qr_data_uri"].startswith("data:image/svg+xml;base64,"))
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_first_enrollment_requires_valid_totp_before_session_is_created(self):
        import time
        challenge = self._login().json()
        secret = challenge["secret"]
        counter = int(time.time() // 30)
        valid_token = self._code(secret, counter)
        invalid_token = "000000" if valid_token != "000000" else "000001"
        invalid = self.client.post(
            "/api/auth/mfa/verify/", data=json.dumps({"token": invalid_token}),
            content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 401)
        verified = self.client.post(
            "/api/auth/mfa/verify/", data=json.dumps({"token": valid_token}),
            content_type="application/json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        self.assertTrue(verified.json()["authenticated"])
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)
        from core.models import MfaFailure
        self.assertFalse(MfaFailure.objects.filter(user=self.user).exists())
        self.assertTrue(self.user.totp_secret_encrypted)
        self.assertFalse(self.user.totp_pending_secret_encrypted)
        recovery_codes = verified.json()["recovery_codes"]
        self.assertEqual(len(recovery_codes), 10)
        self.assertEqual(len(self.user.totp_recovery_codes), 10)
        self.assertNotIn(recovery_codes[0], self.user.totp_recovery_codes)

    def test_recovery_code_is_single_use_and_can_replace_lost_authenticator(self):
        import time
        challenge = self._login().json()
        counter = int(time.time() // 30)
        verified = self.client.post(
            "/api/auth/mfa/verify/",
            data=json.dumps({"token": self._code(challenge["secret"], counter)}),
            content_type="application/json",
        )
        self.assertEqual(verified.status_code, 200, verified.content)
        recovery_code = verified.json()["recovery_codes"][0]
        self.client.post("/api/auth/logout/", data="{}", content_type="application/json")

        second_challenge = self._login()
        self.assertTrue(second_challenge.json()["mfa_required"])
        recovered = self.client.post(
            "/api/auth/mfa/verify/",
            data=json.dumps({"recovery_code": recovery_code}),
            content_type="application/json",
        )
        self.assertEqual(recovered.status_code, 200, recovered.content)
        self.assertTrue(recovered.json()["authenticated"])
        self.assertNotIn("recovery_codes", recovered.json())

        self.client.post("/api/auth/logout/", data="{}", content_type="application/json")
        third_challenge = self._login()
        self.assertTrue(third_challenge.json()["mfa_required"])
        reused = self.client.post(
            "/api/auth/mfa/verify/",
            data=json.dumps({"recovery_code": recovery_code}),
            content_type="application/json",
        )
        self.assertEqual(reused.status_code, 401)

    def test_enabled_totp_rejects_replayed_code(self):
        import time
        from core.mfa import encrypt_totp_secret
        secret = "JBSWY3DPEHPK3PXP"
        counter = int(time.time() // 30)
        self.user.totp_secret_encrypted = encrypt_totp_secret(secret)
        self.user.totp_enabled = True
        self.user.totp_last_counter = counter - 1
        self.user.save(update_fields=["totp_secret_encrypted", "totp_enabled", "totp_last_counter"])
        first = self._login()
        self.assertTrue(first.json()["mfa_required"])
        token = self._code(secret, counter)
        accepted = self.client.post(
            "/api/auth/mfa/verify/", data=json.dumps({"token": token}),
            content_type="application/json",
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.client.post("/api/auth/logout/", data="{}", content_type="application/json")
        second = self._login()
        self.assertTrue(second.json()["mfa_required"])
        replayed = self.client.post(
            "/api/auth/mfa/verify/", data=json.dumps({"token": token}),
            content_type="application/json",
        )
        self.assertEqual(replayed.status_code, 401)



    def test_mfa_lockout_is_shared_across_new_sessions(self):
        from core.mfa import encrypt_totp_secret
        self.user.totp_secret_encrypted = encrypt_totp_secret("JBSWY3DPEHPK3PXP")
        self.user.totp_enabled = True
        self.user.save(update_fields=("totp_secret_encrypted", "totp_enabled"))

        for _session in range(2):
            challenge = self._login(enable_mfa=False)
            self.assertEqual(challenge.status_code, 200, challenge.content)
            self.assertTrue(challenge.json()["mfa_required"])
            for _attempt in range(5):
                failed = self.client.post(
                    "/api/auth/mfa/verify/",
                    data=json.dumps({"token": "000000"}),
                    content_type="application/json",
                )
                self.assertEqual(failed.status_code, 401, failed.content)

        blocked = self._login(enable_mfa=False)
        self.assertEqual(blocked.status_code, 429, blocked.content)

    def test_mfa_multifernet_encrypts_with_primary_and_decrypts_previous_keys(self):
        from cryptography.fernet import Fernet
        from core.mfa import decrypt_totp_secret, encrypt_totp_secret

        primary = Fernet.generate_key().decode("ascii")
        previous = Fernet.generate_key().decode("ascii")
        with override_settings(MFA_ENCRYPTION_KEYS=[primary, previous], MFA_ENCRYPTION_KEY=""):
            encrypted = encrypt_totp_secret("JBSWY3DPEHPK3PXP")
            self.assertEqual(
                Fernet(primary.encode("ascii")).decrypt(encrypted.encode("ascii")),
                b"JBSWY3DPEHPK3PXP",
            )
            legacy = Fernet(previous.encode("ascii")).encrypt(b"JBSWY3DPEHPK3PXP").decode("ascii")
            self.assertEqual(decrypt_totp_secret(legacy), "JBSWY3DPEHPK3PXP")


    def test_locked_mfa_login_clears_a_previous_users_session(self):
        from datetime import timedelta
        from django.utils import timezone
        from core.models import MfaFailure

        other = get_user_model().objects.create_user(
            username="previous-session-before-mfa-lock", password="strong-other-password",
        )
        self.client.force_login(other)
        self.user.totp_enabled = True
        self.user.save(update_fields=("totp_enabled",))
        now = timezone.now()
        MfaFailure.objects.create(
            user=self.user,
            failure_count=10,
            window_started_at=now - timedelta(minutes=1),
            locked_until=now + timedelta(minutes=15),
        )

        response = self._login(enable_mfa=False)
        self.assertEqual(response.status_code, 429, response.content)
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_rotate_encryption_keys_reencrypts_existing_totp_secrets(self):
        from cryptography.fernet import Fernet
        from django.core.management import call_command

        old_mfa_key = self.MFA_KEY
        new_mfa_key = Fernet.generate_key().decode("ascii")
        old_field_key = Fernet.generate_key().decode("ascii")
        new_field_key = Fernet.generate_key().decode("ascii")
        secret = "JBSWY3DPEHPK3PXP"
        old_token = Fernet(old_mfa_key.encode("ascii")).encrypt(secret.encode("ascii")).decode("ascii")
        self.user.totp_secret_encrypted = old_token
        self.user.totp_enabled = True
        self.user.save(update_fields=("totp_secret_encrypted", "totp_enabled"))

        with override_settings(
            MFA_ENCRYPTION_KEYS=[new_mfa_key, old_mfa_key],
            MFA_ENCRYPTION_KEY=old_mfa_key,
            FIELD_ENCRYPTION_KEYS=[new_field_key, old_field_key],
            FIELD_ENCRYPTION_KEY=old_field_key,
        ):
            call_command("rotate_encryption_keys", batch_size=100)
            stored = get_user_model().objects.values_list(
                "totp_secret_encrypted", flat=True,
            ).get(pk=self.user.pk)
            self.assertEqual(
                Fernet(new_mfa_key.encode("ascii")).decrypt(stored.encode("ascii")),
                secret.encode("ascii"),
            )

    def test_company_admin_can_choose_optional_totp(self):
        self.user.company_memberships.update(
            role=CompanyMembership.Role.ADMIN, all_branches=True,
        )
        response = self._login()
        self.assertTrue(response.json()["mfa_required"])
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_missing_mfa_encryption_key_fails_closed(self):
        with override_settings(MFA_ENCRYPTION_KEY=""):
            response = self._login()
        self.assertEqual(response.status_code, 503)
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_mfa_challenge_does_not_preserve_another_users_session(self):
        other = get_user_model().objects.create_user(
            username="previous-session-user", password="strong-other-password",
        )
        self.client.force_login(other)
        response = self._login()
        self.assertTrue(response.json()["mfa_required"])
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_viewer_can_login_without_enabling_optional_totp(self):
        self.user.company_memberships.update(role=CompanyMembership.Role.VIEWER)
        response = self._login(enable_mfa=False)
        self.assertTrue(response.json()["authenticated"])
        self.assertNotIn("mfa_required", response.json())
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)


class SelfServiceAccountSecurityTests(TestCase):
    MFA_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="

    def setUp(self):
        self.override = override_settings(MFA_ENCRYPTION_KEY=self.MFA_KEY)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.user = get_user_model().objects.create_user(
            username="self-service-user", password="strong-self-service-password",
        )
        currency = Currency.objects.create(code="EGP", name_ar="جنيه")
        self.company = Company.objects.create(
            code="SELF-SERVICE", name_ar="شركة اختبار", country="EG",
            activity="commercial", base_currency=currency,
        )
        self.membership = CompanyMembership.objects.create(
            user=self.user, company=self.company, role=CompanyMembership.Role.EMPLOYEE,
        )
        self.client.force_login(self.user)

    @staticmethod
    def _code(secret, counter):
        import base64
        import hashlib
        import hmac
        import struct
        key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
        digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
        offset = digest[-1] & 0x0F
        number = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
        return f"{number:06d}"

    def test_user_can_update_only_own_display_name_and_email(self):
        response = self.client.patch(
            "/api/auth/profile/",
            data=json.dumps({"display_name": "اسم الموظف", "email": "employee@example.test"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.display_name, "اسم الموظف")
        self.assertEqual(self.user.email, "employee@example.test")
        self.assertEqual(response.json()["user"]["id"], self.user.pk)

    def test_user_can_change_own_password_with_current_password(self):
        response = self.client.post(
            "/api/auth/password/",
            data=json.dumps({
                "current_password": "strong-self-service-password",
                "new_password": "A-new-strong-password-2026!",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("A-new-strong-password-2026!"))
        self.assertTrue(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_optional_mfa_can_be_disabled_with_password_and_fresh_totp(self):
        import time
        from core.mfa import encrypt_totp_secret
        secret = "JBSWY3DPEHPK3PXP"
        counter = int(time.time() // 30)
        self.user.totp_secret_encrypted = encrypt_totp_secret(secret)
        self.user.totp_enabled = True
        self.user.totp_last_counter = counter - 1
        self.user.save(update_fields=["totp_secret_encrypted", "totp_enabled", "totp_last_counter"])
        response = self.client.post(
            "/api/auth/mfa/disable/",
            data=json.dumps({
                "current_password": "strong-self-service-password",
                "token": self._code(secret, counter),
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.user.refresh_from_db()
        self.assertFalse(self.user.totp_enabled)
        self.assertFalse(self.user.totp_secret_encrypted)
        self.assertEqual(self.user.totp_recovery_codes, [])

    def test_mandatory_mfa_cannot_be_disabled_by_company_admin(self):
        import time
        from core.mfa import encrypt_totp_secret
        self.membership.role = CompanyMembership.Role.ADMIN
        self.membership.all_branches = True
        self.membership.save(update_fields=("role", "all_branches"))
        secret = "JBSWY3DPEHPK3PXP"
        counter = int(time.time() // 30)
        self.user.totp_secret_encrypted = encrypt_totp_secret(secret)
        self.user.totp_enabled = True
        self.user.totp_last_counter = counter - 1
        self.user.save(update_fields=["totp_secret_encrypted", "totp_enabled", "totp_last_counter"])
        response = self.client.post(
            "/api/auth/mfa/disable/",
            data=json.dumps({
                "current_password": "strong-self-service-password",
                "token": self._code(secret, counter),
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403, response.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.totp_enabled)
