from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0029_sales_line_discount_reasons"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="customerreceipt",
            name="posted_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_customer_receipts", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="customerreceipt",
            name="reversed_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reversed_customer_receipts", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="customerreceipt",
            name="reversed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
