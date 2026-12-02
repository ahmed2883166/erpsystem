# Generated for controlled employee bonus runs.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0037_salary_increase_decisions"),
        ("companies", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="payrollcomponent",
            name="is_bonus",
            field=models.BooleanField(default=False, verbose_name="مكون مكافأة"),
        ),
        migrations.CreateModel(
            name="EmployeeBonusRun",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.CharField(max_length=50)),
                ("effective_date", models.DateField()),
                ("scope", models.CharField(choices=[("all", "كل الموظفين"), ("permanent", "المثبتون"), ("comprehensive_reward", "المكافأة الشاملة"), ("temporary", "المؤقتون"), ("department", "قسم محدد"), ("selected", "موظفون محددون")], default="all", max_length=24)),
                ("employee_ids", models.JSONField(blank=True, default=list)),
                ("excluded_employee_ids", models.JSONField(blank=True, default=list)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("calculated", "تم الاحتساب"), ("approved", "معتمدة"), ("included", "أدرجت في دورة المرتبات")], default="draft", max_length=16)),
                ("reason", models.TextField(blank=True)),
                ("notes", models.TextField(blank=True)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="employee_bonus_runs_approved", to=settings.AUTH_USER_MODEL)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.company")),
                ("component", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bonus_runs", to="hr.payrollcomponent")),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="employee_bonus_runs_created", to=settings.AUTH_USER_MODEL)),
                ("department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="bonus_runs", to="hr.department")),
                ("payroll_cycle", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="bonus_runs", to="hr.payrollcycle")),
            ],
            options={"ordering": ("-effective_date", "-id")},
        ),
        migrations.AddConstraint(
            model_name="employeebonusrun",
            constraint=models.UniqueConstraint(fields=("company", "number"), name="uq_hr_bonus_run_number"),
        ),
        migrations.CreateModel(
            name="EmployeeBonusLine",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("basic_salary_snapshot", models.DecimalField(decimal_places=4, max_digits=18)),
                ("amount", models.DecimalField(decimal_places=4, max_digits=18)),
                ("currency_code_snapshot", models.CharField(max_length=8)),
                ("calculation_snapshot", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("employee", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="bonus_lines", to="hr.employee")),
                ("run", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="hr.employeebonusrun")),
            ],
            options={"ordering": ("employee__code",)},
        ),
        migrations.AddConstraint(
            model_name="employeebonusline",
            constraint=models.UniqueConstraint(fields=("run", "employee"), name="uq_hr_bonus_run_employee"),
        ),
        migrations.AddConstraint(
            model_name="employeebonusline",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="ck_hr_bonus_line_positive"),
        ),
    ]
