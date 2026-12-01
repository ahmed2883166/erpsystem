from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("companies", "0012_companymembership_internal_auditor_role"),
    ]

    operations = [
        migrations.AlterField(
            model_name="companymembership",
            name="role",
            field=models.CharField(
                choices=[
                    ("admin", "مدير شركة"),
                    ("accountant", "محاسب"),
                    ("viewer", "مشاهد"),
                    ("warehouse_clerk", "أمين مخزن"),
                    ("hr_manager", "مدير الموارد البشرية"),
                    ("hr_officer", "شؤون العاملين"),
                    ("payroll_officer", "مسؤول الرواتب"),
                    ("attendance_officer", "مسؤول الحضور والانصراف"),
                    ("hr_auditor", "مراجع الموارد البشرية"),
                    ("internal_auditor", "مراجع داخلي"),
                    ("purchasing_manager", "مدير المشتريات"),
                    ("purchasing_officer", "مسؤول المشتريات"),
                    ("sales_manager", "مدير المبيعات"),
                    ("sales_officer", "مسؤول المبيعات"),
                    ("warehouse_manager", "مدير المخازن"),
                    ("employee", "موظف"),
                ],
                default="viewer",
                max_length=24,
            ),
        ),
    ]
