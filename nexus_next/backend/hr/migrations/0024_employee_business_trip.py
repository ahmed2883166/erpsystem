# Generated for the employee business-trip workflow.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("companies", "0001_initial"),
        ("hr", "0023_employee_leave_balance"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmployeeBusinessTrip",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("destination", models.CharField(max_length=180)),
                ("purpose", models.TextField()),
                ("start_date", models.DateField()),
                ("end_date", models.DateField()),
                ("exchange_rate", models.DecimalField(decimal_places=8, default=1, max_digits=18)),
                ("per_diem_rate", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("per_diem_days", models.DecimalField(decimal_places=2, default=0, max_digits=8)),
                ("expected_expenses", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("advance_amount", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("actual_expenses", models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
                ("settlement_note", models.TextField(blank=True)),
                ("settlement_date", models.DateField(blank=True, null=True)),
                ("status", models.CharField(choices=[("pending", "بانتظار الاعتماد"), ("approved", "معتمدة"), ("rejected", "مرفوضة"), ("settled", "تمت التسوية")], default="pending", max_length=12)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_hr_business_trips", to=settings.AUTH_USER_MODEL)),
                ("decided_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="decided_hr_business_trips", to=settings.AUTH_USER_MODEL)),
                ("settled_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="settled_hr_business_trips", to=settings.AUTH_USER_MODEL)),
                ("currency", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.currency")),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="business_trips", to="hr.employee")),
            ],
            options={
                "ordering": ("-start_date", "-id"),
                "indexes": [models.Index(fields=["employee", "status", "start_date"], name="hr_trip_emp_status_idx")],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("end_date__gte", models.F("start_date"))), name="ck_hr_trip_dates"),
                    models.CheckConstraint(condition=models.Q(("exchange_rate__gt", 0)), name="ck_hr_trip_fx_positive"),
                    models.CheckConstraint(condition=models.Q(("per_diem_rate__gte", 0), ("per_diem_days__gte", 0), ("expected_expenses__gte", 0), ("advance_amount__gte", 0)), name="ck_hr_trip_amounts_nonnegative"),
                    models.CheckConstraint(condition=models.Q(("actual_expenses__isnull", True), ("actual_expenses__gte", 0), _connector="OR"), name="ck_hr_trip_actual_nonnegative"),
                ],
            },
        ),
    ]
