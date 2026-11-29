from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_user_theme_preference")]

    operations = [
        migrations.AddField(model_name="user", name="totp_secret_encrypted", field=models.CharField(blank=True, max_length=512)),
        migrations.AddField(model_name="user", name="totp_pending_secret_encrypted", field=models.CharField(blank=True, max_length=512)),
        migrations.AddField(model_name="user", name="totp_enabled", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="user", name="totp_last_counter", field=models.BigIntegerField(default=-1)),
    ]
