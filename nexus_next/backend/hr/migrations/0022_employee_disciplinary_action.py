from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0021_alter_jobposition_job_level"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmployeeDisciplinaryAction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(choices=[("verbal_warning", "تنبيه شفهي"), ("written_warning", "إنذار كتابي"), ("investigation", "إحالة للتحقيق"), ("deduction", "خصم"), ("suspension", "إيقاف عن العمل")], max_length=24)),
                ("incident_date", models.DateField()),
                ("effective_from", models.DateField(blank=True, null=True)),
                ("effective_to", models.DateField(blank=True, null=True)),
                ("deduction_amount", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("reason", models.TextField()),
                ("employee_response", models.TextField(blank=True)),
                ("reference", models.CharField(blank=True, max_length=60)),
                ("status", models.CharField(choices=[("pending", "بانتظار الاعتماد"), ("approved", "معتمد"), ("rejected", "مرفوض")], default="pending", max_length=12)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_hr_disciplinary_actions", to=settings.AUTH_USER_MODEL)),
                ("decided_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="decided_hr_disciplinary_actions", to=settings.AUTH_USER_MODEL)),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="disciplinary_actions", to="hr.employee")),
            ],
            options={
                "ordering": ("-incident_date", "-id"),
                "indexes": [models.Index(fields=["employee", "status", "incident_date"], name="hr_disc_emp_status_idx")],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("deduction_amount__gte", 0)), name="ck_hr_disc_deduction_nonnegative"),
                    models.CheckConstraint(condition=models.Q(("effective_to__isnull", True), ("effective_from__isnull", True), ("effective_to__gte", models.F("effective_from")), _connector="OR"), name="ck_hr_disc_effective_dates"),
                ],
            },
        ),
    ]
