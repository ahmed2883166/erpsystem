from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0017_candidate_employee_link"),
    ]

    operations = [
        migrations.AddField(
            model_name="department",
            name="parent",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="children", to="hr.department"),
        ),
        migrations.CreateModel(
            name="JobGrade",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=30)),
                ("name_ar", models.CharField(max_length=120)),
                ("min_salary", models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
                ("max_salary", models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
                ("description", models.TextField(blank=True)),
                ("is_active", models.BooleanField(default=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.company")),
            ],
            options={
                "ordering": ("code",),
                "constraints": [
                    models.UniqueConstraint(fields=("company", "code"), name="uq_hr_job_grade_code"),
                    models.CheckConstraint(
                        condition=models.Q(("min_salary__isnull", True), ("max_salary__isnull", True), ("max_salary__gte", models.F("min_salary")), _connector="OR"),
                        name="ck_hr_job_grade_salary_range",
                    ),
                ],
            },
        ),
        migrations.AddField(
            model_name="jobposition",
            name="grade",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="positions", to="hr.jobgrade"),
        ),
    ]
