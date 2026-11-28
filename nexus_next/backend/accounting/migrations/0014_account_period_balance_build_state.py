from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0013_account_period_balance"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccountPeriodBalanceBuildState",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("is_complete", models.BooleanField(default=False)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("company", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="account_period_balance_build_state",
                    to="companies.company",
                )),
            ],
        ),
    ]
