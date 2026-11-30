from django.db import migrations, models
import django.db.models.deletion


def assign_existing_installments_to_schedule_year(apps, schema_editor):
    Installment = apps.get_model("accounting", "AccrualInstallment")
    Schedule = apps.get_model("accounting", "AccrualSchedule")
    db_alias = schema_editor.connection.alias
    for item in Installment.objects.using(db_alias).filter(fiscal_year__isnull=True).iterator():
        year_id = Schedule.objects.using(db_alias).filter(pk=item.schedule_id).values_list(
            "fiscal_year_id", flat=True
        ).first()
        if year_id:
            Installment.objects.using(db_alias).filter(pk=item.pk).update(fiscal_year_id=year_id)


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0018_accrual_journal_source"),
        ("companies", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="accrualinstallment",
            name="fiscal_year",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="accrual_installments",
                to="companies.fiscalyear",
            ),
        ),
        migrations.RunPython(
            assign_existing_installments_to_schedule_year,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="accrualinstallment",
            name="fiscal_year",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="accrual_installments",
                to="companies.fiscalyear",
            ),
        ),
    ]
