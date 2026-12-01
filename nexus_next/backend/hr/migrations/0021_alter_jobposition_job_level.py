from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0020_recruitment_offer_contract_end_date"),
    ]

    operations = [
        migrations.AlterField(
            model_name="jobposition",
            name="job_level",
            field=models.CharField(
                blank=True,
                max_length=80,
                verbose_name="المستوى الوظيفي",
            ),
        ),
    ]
