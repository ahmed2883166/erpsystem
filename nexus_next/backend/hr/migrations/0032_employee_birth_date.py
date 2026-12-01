from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0031_payroll_ruleset_retirement_age"),
    ]

    operations = [
        migrations.AddField(
            model_name="employee",
            name="birth_date",
            field=models.DateField(blank=True, null=True, verbose_name="تاريخ الميلاد"),
        ),
    ]
