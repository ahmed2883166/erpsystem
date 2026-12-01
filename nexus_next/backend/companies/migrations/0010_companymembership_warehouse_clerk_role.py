from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("companies", "0009_branch_fiscal_periods"),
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
                ],
                default="viewer",
                max_length=16,
            ),
        ),
    ]
