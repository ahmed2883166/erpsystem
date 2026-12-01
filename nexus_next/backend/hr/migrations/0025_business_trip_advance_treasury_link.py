import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0024_employee_business_trip"),
        ("accounting", "0001_initial"),
        ("treasury", "0017_petty_cash_controls"),
    ]

    operations = [
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="advance_receivable_account",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="employee_business_trip_advances",
                to="accounting.chartofaccount",
            ),
        ),
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="advance_transaction",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="employee_business_trip_advance",
                to="treasury.treasurytransaction",
            ),
        ),
    ]
