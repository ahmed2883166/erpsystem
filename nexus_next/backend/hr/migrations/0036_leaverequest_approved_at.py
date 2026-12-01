from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0035_payroll_responsibility_actors"),
    ]

    operations = [
        migrations.AddField(
            model_name="leaverequest",
            name="approved_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
