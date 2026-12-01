from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0003_preserve_audit_references"),
    ]

    operations = [
        migrations.AddField(
            model_name="auditevent",
            name="actor_username_snapshot",
            field=models.CharField(blank=True, editable=False, max_length=150),
        ),
        migrations.AddField(
            model_name="auditevent",
            name="actor_name_snapshot",
            field=models.CharField(blank=True, editable=False, max_length=180),
        ),
    ]
