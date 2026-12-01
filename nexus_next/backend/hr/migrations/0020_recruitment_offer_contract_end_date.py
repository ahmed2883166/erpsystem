from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0019_recruitment_interview_score"),
    ]

    operations = [
        migrations.AddField(
            model_name="recruitmentoffer",
            name="contract_end_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
