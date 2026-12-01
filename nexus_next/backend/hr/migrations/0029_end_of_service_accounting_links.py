from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0020_alter_accountperiodbalance_source_type"),
        ("hr", "0028_end_of_service_settlement"),
    ]

    operations = [
        migrations.AddField(
            model_name="endofservicesettlement",
            name="settlement_expense_account",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="end_of_service_expenses",
                to="accounting.chartofaccount",
            ),
        ),
        migrations.AddField(
            model_name="endofservicesettlement",
            name="settlement_payable_account",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="end_of_service_payables",
                to="accounting.chartofaccount",
            ),
        ),
        migrations.AddField(
            model_name="endofservicesettlement",
            name="settlement_journal_entry",
            field=models.OneToOneField(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="end_of_service_settlement",
                to="accounting.journalentry",
            ),
        ),
    ]
