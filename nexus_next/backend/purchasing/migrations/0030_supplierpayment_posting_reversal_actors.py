from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("purchasing", "0029_document_responsibility_actors"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="supplierpayment",
            name="posted_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_supplier_payments", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="supplierpayment",
            name="reversed_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reversed_supplier_payments", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="supplierpayment",
            name="reversed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
