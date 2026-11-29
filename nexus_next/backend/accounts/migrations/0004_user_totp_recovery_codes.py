from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_user_totp"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="totp_recovery_codes",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
