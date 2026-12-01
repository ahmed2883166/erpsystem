from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0020_alter_accountperiodbalance_source_type"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="journalentry", name="posted_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_journals", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="journalentry", name="reversed_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reversed_journals", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="journalentry", name="reversed_at", field=models.DateTimeField(blank=True, null=True)),
    ]
