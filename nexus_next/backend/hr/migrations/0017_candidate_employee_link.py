from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0016_recruitment_and_job_capacity"),
    ]

    operations = [
        migrations.AddField(
            model_name="recruitmentcandidate",
            name="employee",
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="recruitment_source", to="hr.employee"),
        ),
    ]
