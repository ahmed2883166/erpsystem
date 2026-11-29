import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("companies", "0005_fiscal_periods"),
        ("companies", "0008_company_multi_activity"),
    ]

    operations = [
        migrations.AddField(
            model_name="fiscalperiod",
            name="branch",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="fiscal_periods",
                to="companies.branch",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="fiscalperiod",
            name="uq_fiscal_period_year_name",
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.UniqueConstraint(
                fields=("fiscal_year", "name"),
                condition=Q(branch__isnull=True),
                name="uq_fiscal_period_year_name",
            ),
        ),
        migrations.AddConstraint(
            model_name="fiscalperiod",
            constraint=models.UniqueConstraint(
                fields=("fiscal_year", "branch", "name"),
                condition=Q(branch__isnull=False),
                name="uq_fiscal_period_branch_name",
            ),
        ),
        migrations.RemoveIndex(
            model_name="fiscalperiod",
            name="fiscal_period_status_idx",
        ),
        migrations.AddIndex(
            model_name="fiscalperiod",
            index=models.Index(
                fields=["fiscal_year", "branch", "status", "start_date"],
                name="fiscal_period_status_idx",
            ),
        ),
    ]
