from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import hr.fields


class Migration(migrations.Migration):

    dependencies = [
        ("companies", "0003_companymembership_branch_scope"),
        ("hr", "0014_employee_insurance_employment_profile"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmployeeFamilyMember",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("full_name", models.CharField(max_length=180)),
                ("relation", models.CharField(choices=[("spouse", "زوج/زوجة"), ("son", "ابن"), ("daughter", "ابنة"), ("father", "والد"), ("mother", "والدة"), ("other", "أخرى")], max_length=12)),
                ("national_id", hr.fields.EncryptedCharField(blank=True, max_length=512)),
                ("national_id_hash", models.CharField(blank=True, db_index=True, default="", editable=False, max_length=64)),
                ("birth_date", models.DateField(blank=True, null=True)),
                ("is_dependent", models.BooleanField(default=False)),
                ("phone", models.CharField(blank=True, max_length=40)),
                ("notes", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="family_members", to="hr.employee")),
            ],
            options={"ordering": ("relation", "full_name")},
        ),
        migrations.AddIndex(
            model_name="employeefamilymember",
            index=models.Index(fields=["employee", "relation"], name="hr_family_employee_idx"),
        ),
        migrations.CreateModel(
            name="EmployeeContract",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(max_length=50)),
                ("contract_type", models.CharField(choices=[("permanent", "دائم"), ("fixed", "محدد المدة"), ("temporary", "مؤقت"), ("part_time", "دوام جزئي")], max_length=16)),
                ("start_date", models.DateField()),
                ("end_date", models.DateField(blank=True, null=True)),
                ("basic_salary_snapshot", models.DecimalField(decimal_places=4, max_digits=18)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("active", "ساري"), ("expired", "منتهي"), ("cancelled", "ملغي")], default="draft", max_length=12)),
                ("document_name", models.CharField(blank=True, max_length=255)),
                ("document_reference", models.CharField(blank=True, max_length=500)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("currency", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.currency")),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="contracts", to="hr.employee")),
            ],
            options={"ordering": ("-start_date", "-id")},
        ),
        migrations.AddConstraint(
            model_name="employeecontract",
            constraint=models.UniqueConstraint(fields=("employee", "reference"), name="uq_hr_contract_reference"),
        ),
        migrations.AddConstraint(
            model_name="employeecontract",
            constraint=models.CheckConstraint(condition=models.Q(("end_date__isnull", True), ("end_date__gte", models.F("start_date")), _connector="OR"), name="ck_hr_contract_dates"),
        ),
        migrations.AddConstraint(
            model_name="employeecontract",
            constraint=models.CheckConstraint(condition=models.Q(("basic_salary_snapshot__gte", 0)), name="ck_hr_contract_salary_nonnegative"),
        ),
        migrations.CreateModel(
            name="EmployeeEmploymentEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_type", models.CharField(choices=[("hired", "تعيين"), ("transfer", "نقل"), ("promotion", "ترقية"), ("status_change", "تغيير حالة"), ("contract_change", "تغيير عقد"), ("resigned", "استقالة"), ("retired", "إحالة للمعاش"), ("terminated", "إنهاء خدمة")], max_length=20)),
                ("effective_date", models.DateField()),
                ("previous_status", models.CharField(blank=True, choices=[("active", "نشط"), ("leave", "إجازة"), ("unpaid_leave", "إجازة بدون راتب"), ("suspended", "موقوف"), ("resigned", "مستقيل"), ("retired", "متقاعد")], max_length=16)),
                ("new_status", models.CharField(blank=True, choices=[("active", "نشط"), ("leave", "إجازة"), ("unpaid_leave", "إجازة بدون راتب"), ("suspended", "موقوف"), ("resigned", "مستقيل"), ("retired", "متقاعد")], max_length=16)),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="employment_events", to="hr.employee")),
                ("new_branch", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_new_employee_events", to="companies.branch")),
                ("new_department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_new_employee_events", to="hr.department")),
                ("new_position", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_new_employee_events", to="hr.jobposition")),
                ("previous_branch", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_previous_employee_events", to="companies.branch")),
                ("previous_department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_previous_employee_events", to="hr.department")),
                ("previous_position", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_previous_employee_events", to="hr.jobposition")),
            ],
            options={"ordering": ("-effective_date", "-id")},
        ),
        migrations.AddIndex(
            model_name="employeeemploymentevent",
            index=models.Index(fields=["employee", "effective_date"], name="hr_emp_event_date_idx"),
        ),
    ]
