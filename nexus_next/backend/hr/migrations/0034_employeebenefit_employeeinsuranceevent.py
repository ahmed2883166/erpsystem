from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0033_end_of_service_custody_clearance"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmployeeInsuranceEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("action", models.CharField(choices=[("enrolled", "اشتراك"), ("wage_changed", "تعديل الأجر التأميني"), ("suspended", "إيقاف مؤقت"), ("reactivated", "إعادة تفعيل"), ("withdrawn", "استبعاد نهائي")], max_length=16)),
                ("effective_date", models.DateField()),
                ("insurance_wage_snapshot", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("reference", models.CharField(blank=True, max_length=100)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="insurance_events", to="hr.employee")),
            ],
            options={
                "ordering": ("-effective_date", "-id"),
                "indexes": [models.Index(fields=["employee", "effective_date"], name="hr_ins_event_date_idx")],
                "constraints": [models.CheckConstraint(condition=models.Q(("insurance_wage_snapshot__gte", 0)), name="ck_hr_ins_event_wage_nonnegative")],
            },
        ),
        migrations.CreateModel(
            name="EmployeeBenefit",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("benefit_type", models.CharField(choices=[("health", "رعاية طبية"), ("life", "تأمين حياة"), ("transport", "انتقالات"), ("meals", "وجبات"), ("housing", "سكن"), ("other", "أخرى")], max_length=12)),
                ("name", models.CharField(max_length=160)),
                ("provider", models.CharField(blank=True, max_length=160)),
                ("policy_reference", models.CharField(blank=True, max_length=100)),
                ("effective_from", models.DateField()),
                ("effective_to", models.DateField(blank=True, null=True)),
                ("monthly_company_cost", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("monthly_employee_share", models.DecimalField(decimal_places=4, default=0, max_digits=18)),
                ("status", models.CharField(choices=[("active", "سارية"), ("suspended", "موقوفة"), ("ended", "منتهية")], default="active", max_length=12)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="benefits", to="hr.employee")),
            ],
            options={
                "ordering": ("-effective_from", "-id"),
                "indexes": [models.Index(fields=["employee", "status", "effective_from"], name="hr_benefit_employee_status_idx")],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(("effective_to__isnull", True), ("effective_to__gte", models.F("effective_from")), _connector="OR"), name="ck_hr_benefit_dates"),
                    models.CheckConstraint(condition=models.Q(("monthly_company_cost__gte", 0), ("monthly_employee_share__gte", 0)), name="ck_hr_benefit_amounts_nonnegative"),
                ],
            },
        ),
    ]
