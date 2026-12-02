# Generated for salary increase decisions.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0036_leaverequest_approved_at"),
        ("companies", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SalaryIncreaseDecision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.CharField(max_length=50)),
                ("issued_on", models.DateField()),
                ("effective_month", models.DateField(help_text="يجب أن يكون أول يوم من شهر التطبيق.")),
                ("method", models.CharField(choices=[("percentage", "نسبة مئوية"), ("fixed", "مبلغ ثابت")], max_length=16)),
                ("value", models.DecimalField(decimal_places=4, max_digits=18)),
                ("scope", models.CharField(choices=[("all", "كل الموظفين"), ("permanent", "المثبتون فقط"), ("comprehensive_reward", "المكافأة الشاملة فقط"), ("temporary", "المؤقتون فقط"), ("department", "إدارة أو قسم"), ("selected", "موظفون محددون")], default="all", max_length=24)),
                ("employee_ids", models.JSONField(blank=True, default=list)),
                ("excluded_employee_ids", models.JSONField(blank=True, default=list)),
                ("reason", models.TextField()),
                ("notes", models.TextField(blank=True)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("approved", "معتمد"), ("applied", "مطبق")], default="draft", max_length=12)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("applied_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="salary_increase_decisions_approved", to=settings.AUTH_USER_MODEL)),
                ("applied_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="salary_increase_decisions_applied", to=settings.AUTH_USER_MODEL)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.company")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="salary_increase_decisions_created", to=settings.AUTH_USER_MODEL)),
                ("department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="salary_increase_decisions", to="hr.department")),
            ],
            options={"ordering": ("-effective_month", "-id")},
        ),
        migrations.AddConstraint(model_name="salaryincreasedecision", constraint=models.UniqueConstraint(fields=("company", "number"), name="uq_hr_salary_increase_number")),
        migrations.AddConstraint(model_name="salaryincreasedecision", constraint=models.CheckConstraint(condition=models.Q(("value__gt", 0)), name="ck_hr_salary_increase_positive")),
        migrations.AddIndex(model_name="salaryincreasedecision", index=models.Index(fields=["company", "effective_month", "status"], name="hr_salary_raise_scope_idx")),
        migrations.CreateModel(
            name="SalaryIncreaseLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("previous_salary", models.DecimalField(decimal_places=4, max_digits=18)),
                ("increase_amount", models.DecimalField(decimal_places=4, max_digits=18)),
                ("new_salary", models.DecimalField(decimal_places=4, max_digits=18)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("decision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="hr.salaryincreasedecision")),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="salary_increase_lines", to="hr.employee")),
                ("salary_history", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="increase_line", to="hr.employeesalaryhistory")),
            ],
            options={"ordering": ("employee__code",)},
        ),
        migrations.AddConstraint(model_name="salaryincreaseline", constraint=models.UniqueConstraint(fields=("decision", "employee"), name="uq_hr_salary_raise_employee")),
        migrations.AddConstraint(model_name="salaryincreaseline", constraint=models.CheckConstraint(condition=models.Q(("previous_salary__gte", 0), ("increase_amount__gt", 0), ("new_salary__gte", 0)), name="ck_hr_salary_raise_line_amounts")),
    ]
