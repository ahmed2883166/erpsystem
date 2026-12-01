from django.core import mail
from django.test import SimpleTestCase, override_settings

from accounting.management.commands.verify_account_period_balances import Command


class RollupVerificationAlertTests(SimpleTestCase):
    def setUp(self):
        mail.outbox = []

    @override_settings(
        ROLLUP_ALERT_EMAILS=["finance@example.test"],
        EMAIL_HOST="smtp.example.test",
        DEFAULT_FROM_EMAIL="admrail@example.test",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    )
    def test_mismatch_alert_includes_company_and_count(self):
        Command()._send_failure_alert(company_id=27, mismatch_count=4)

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["finance@example.test"])
        self.assertIn("Company ID: 27", message.body)
        self.assertIn("Mismatch count: 4", message.body)

    @override_settings(
        ROLLUP_ALERT_EMAILS=[],
        EMAIL_HOST="",
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    )
    def test_missing_email_configuration_does_not_raise(self):
        Command()._send_failure_alert(company_id=None, mismatch_count=1)
        self.assertEqual(len(mail.outbox), 0)
