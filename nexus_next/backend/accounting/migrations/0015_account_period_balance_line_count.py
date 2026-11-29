from django.db import migrations, models


def invalidate_existing_rollup_verification(apps, schema_editor):
    BuildState = apps.get_model("accounting", "AccountPeriodBalanceBuildState")
    BuildState.objects.update(is_complete=False, verified_at=None)


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0014_account_period_balance_build_state"),
    ]

    operations = [
        migrations.AddField(
            model_name="accountperiodbalance",
            name="line_count",
            field=models.PositiveBigIntegerField(default=0),
        ),
        migrations.RunPython(
            invalidate_existing_rollup_verification,
            migrations.RunPython.noop,
        ),
    ]
