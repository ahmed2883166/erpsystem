from django.db import migrations, models


def backfill_employment_status(apps, schema_editor):
    Employee = apps.get_model("hr", "Employee")
    Employee.objects.filter(status="unpaid_leave").update(employment_status="unpaid_leave")
    Employee.objects.filter(status="resigned").update(employment_status="resigned")
    retired = Employee.objects.filter(status="retired")
    retired.update(employment_status="retired")
    retired.exclude(termination_date__isnull=True).update(
        pension_date=models.F("termination_date"),
    )


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0013_alter_employee_bank_account_hash_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="employee",
            name="is_insured",
            field=models.BooleanField(default=False, verbose_name="خاضع للتأمينات"),
        ),
        migrations.AddField(
            model_name="employee",
            name="insurance_wage",
            field=models.DecimalField(decimal_places=4, default=0, max_digits=18, verbose_name="الأجر التأميني"),
        ),
        migrations.AddField(
            model_name="employee",
            name="employment_status",
            field=models.CharField(
                choices=[
                    ("permanent", "مثبت"),
                    ("comprehensive_reward", "مكافأة شاملة"),
                    ("unpaid_leave", "إجازة بدون عمل"),
                    ("resigned", "استقالة"),
                    ("retired", "معاش"),
                ],
                default="permanent",
                max_length=24,
            ),
        ),
        migrations.AddField(
            model_name="employee",
            name="pension_date",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.RunPython(backfill_employment_status, migrations.RunPython.noop),
    ]
