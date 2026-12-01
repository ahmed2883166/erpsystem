from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("companies", "0013_companymembership_operational_roles"),
    ]

    operations = [
        migrations.AddField(
            model_name="companymembership",
            name="module_denials",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
