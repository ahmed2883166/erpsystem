import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0025_business_trip_advance_treasury_link"),
        ("accounting", "0001_initial"),
        ("treasury", "0017_petty_cash_controls"),
    ]

    operations = [
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="settlement_expense_account",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="employee_business_trip_expenses", to="accounting.chartofaccount",
            ),
        ),
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="settlement_payable_account",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="employee_business_trip_payables", to="accounting.chartofaccount",
            ),
        ),
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="settlement_journal_entry",
            field=models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="employee_business_trip_settlement", to="accounting.journalentry",
            ),
        ),
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="settlement_cash_transaction",
            field=models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="employee_business_trip_settlement_cash", to="treasury.treasurytransaction",
            ),
        ),
    ]
