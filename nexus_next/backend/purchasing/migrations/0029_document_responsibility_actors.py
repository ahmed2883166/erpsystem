from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("purchasing", "0028_branch_purchase_policy"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="purchaseorder",
            name="confirmed_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="confirmed_purchase_orders", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="purchaseinvoice",
            name="posted_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_purchase_invoices", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="purchaserequisition",
            name="submitted_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="submitted_purchase_requisitions", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="purchaserequisition",
            name="submitted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
