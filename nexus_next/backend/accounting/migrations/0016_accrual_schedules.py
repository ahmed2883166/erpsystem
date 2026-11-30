# Generated for periodic prepaid, deferred and accrued accounting schedules.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0015_account_period_balance_line_count"),
        ("companies", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AccrualSchedule",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("prepaid_expense", "مصروفات مقدمة"), ("deferred_revenue", "إيرادات مقدمة"), ("accrued_expense", "مصروفات مستحقة"), ("accrued_revenue", "إيرادات مستحقة")], max_length=24)),
                ("description", models.CharField(max_length=300)),
                ("start_date", models.DateField()),
                ("end_date", models.DateField()),
                ("total_amount", models.DecimalField(decimal_places=4, max_digits=20)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("approved", "معتمدة"), ("completed", "مكتملة"), ("cancelled", "ملغاة")], default="draft", max_length=12)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="approved_accrual_schedules", to=settings.AUTH_USER_MODEL)),
                ("branch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="accrual_schedules", to="companies.branch")),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="accrual_schedules", to="companies.company")),
                ("cost_center", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="accrual_schedules", to="accounting.costcenter")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_accrual_schedules", to=settings.AUTH_USER_MODEL)),
                ("credit_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="accrual_credit_schedules", to="accounting.chartofaccount")),
                ("debit_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="accrual_debit_schedules", to="accounting.chartofaccount")),
                ("fiscal_year", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="accrual_schedules", to="companies.fiscalyear")),
                ("source_journal", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="accrual_schedules", to="accounting.journalentry")),
            ],
            options={"ordering": ("-start_date", "-id"), "indexes": [models.Index(fields=["company", "branch", "status", "start_date"], name="accrual_scope_status_idx")], "constraints": [
                models.CheckConstraint(condition=models.Q(("total_amount__gt", 0)), name="ck_accrual_amount_positive"),
                models.CheckConstraint(condition=models.Q(("end_date__gte", models.F("start_date"))), name="ck_accrual_dates"),
            ]},
        ),
        migrations.CreateModel(
            name="AccrualInstallment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("period_start", models.DateField()),
                ("period_end", models.DateField()),
                ("amount", models.DecimalField(decimal_places=4, max_digits=20)),
                ("posted_at", models.DateTimeField(blank=True, null=True)),
                ("journal_entry", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="accrual_installment", to="accounting.journalentry")),
                ("schedule", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="installments", to="accounting.accrualschedule")),
            ],
            options={"ordering": ("period_start", "id"), "constraints": [
                models.UniqueConstraint(fields=("schedule", "period_start"), name="uq_accrual_schedule_period"),
                models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_accrual_installment_positive"),
                models.CheckConstraint(condition=models.Q(("period_end__gte", models.F("period_start"))), name="ck_accrual_installment_dates"),
            ]},
        ),
    ]
