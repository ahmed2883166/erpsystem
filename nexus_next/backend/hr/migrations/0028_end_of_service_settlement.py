from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("companies", "0001_initial"),
        ("hr", "0027_business_trip_exchange_rate_date"),
        ("treasury", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EndOfServiceRuleSet",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=120)),
                ("effective_from", models.DateField()),
                ("effective_to", models.DateField(blank=True, null=True)),
                ("monthly_multiplier", models.DecimalField(decimal_places=4, default=1, max_digits=8)),
                ("max_service_months", models.PositiveSmallIntegerField(default=20)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.company")),
            ],
            options={"ordering": ("-effective_from",)},
        ),
        migrations.CreateModel(
            name="EndOfServiceSettlement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("service_start_date", models.DateField()),
                ("service_end_date", models.DateField()),
                ("service_months", models.PositiveIntegerField()),
                ("eligible_months", models.PositiveSmallIntegerField()),
                ("basic_salary_snapshot", models.DecimalField(decimal_places=4, max_digits=18)),
                ("monthly_multiplier_snapshot", models.DecimalField(decimal_places=4, max_digits=8)),
                ("max_service_months_snapshot", models.PositiveSmallIntegerField()),
                ("base_entitlement", models.DecimalField(decimal_places=4, max_digits=18)),
                ("leave_balance_days_snapshot", models.DecimalField(decimal_places=2, default=0, max_digits=8)),
                ("leave_daily_divisor_snapshot", models.DecimalField(decimal_places=4, default=30, max_digits=8)),
                ("leave_cash_snapshot", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("outstanding_loans_snapshot", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("additional_entitlements", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("deductions", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("net_amount", models.DecimalField(decimal_places=4, max_digits=18)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("pending", "بانتظار الاعتماد"), ("approved", "معتمدة"), ("rejected", "مرفوضة"), ("paid", "تم الصرف")], default="draft", max_length=12)),
                ("reason", models.TextField()),
                ("notes", models.TextField(blank=True)),
                ("submitted_at", models.DateTimeField(blank=True, null=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("paid_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="approved_eos_settlements", to=settings.AUTH_USER_MODEL)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_eos_settlements", to=settings.AUTH_USER_MODEL)),
                ("currency", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.currency")),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="end_of_service_settlements", to="hr.employee")),
                ("paid_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="paid_eos_settlements", to=settings.AUTH_USER_MODEL)),
                ("rule_set", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="settlements", to="hr.endofserviceruleset")),
                ("treasury_transaction", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="end_of_service_settlement", to="treasury.treasurytransaction")),
            ],
            options={"ordering": ("-service_end_date", "-id")},
        ),
        migrations.AddConstraint(
            model_name="endofserviceruleset",
            constraint=models.UniqueConstraint(fields=("company", "name", "effective_from"), name="uq_hr_eos_rule_version"),
        ),
        migrations.AddConstraint(
            model_name="endofserviceruleset",
            constraint=models.CheckConstraint(condition=models.Q(("effective_to__isnull", True), ("effective_to__gte", models.F("effective_from")), _connector="OR"), name="ck_hr_eos_rule_dates"),
        ),
        migrations.AddConstraint(
            model_name="endofserviceruleset",
            constraint=models.CheckConstraint(condition=models.Q(("monthly_multiplier__gt", 0), ("max_service_months__gt", 0), ("max_service_months__lte", 20)), name="ck_hr_eos_rule_values"),
        ),
        migrations.AddConstraint(
            model_name="endofservicesettlement",
            constraint=models.UniqueConstraint(condition=models.Q(("status", "rejected"), _negated=True), fields=("employee", "service_end_date"), name="uq_hr_eos_employee_end_date"),
        ),
        migrations.AddConstraint(
            model_name="endofservicesettlement",
            constraint=models.CheckConstraint(condition=models.Q(("service_end_date__gte", models.F("service_start_date"))), name="ck_hr_eos_service_dates"),
        ),
        migrations.AddConstraint(
            model_name="endofservicesettlement",
            constraint=models.CheckConstraint(condition=models.Q(("basic_salary_snapshot__gte", 0), ("monthly_multiplier_snapshot__gt", 0), ("base_entitlement__gte", 0), ("leave_balance_days_snapshot__gte", 0), ("leave_daily_divisor_snapshot__gt", 0), ("leave_cash_snapshot__gte", 0), ("outstanding_loans_snapshot__gte", 0), ("additional_entitlements__gte", 0), ("deductions__gte", 0), ("net_amount__gt", 0)), name="ck_hr_eos_amounts_nonnegative"),
        ),
        migrations.AddIndex(
            model_name="endofservicesettlement",
            index=models.Index(fields=["employee", "status"], name="hr_eos_employee_status_idx"),
        ),
    ]
