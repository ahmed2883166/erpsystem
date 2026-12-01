from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0027_receipt_batch_print_snapshot"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="salesquotation",
            name="sent_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="sent_sales_quotations", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="salesquotation",
            name="accepted_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="accepted_sales_quotations", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="salesquotation",
            name="rejected_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="rejected_sales_quotations", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="salesorder",
            name="confirmed_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="confirmed_sales_orders", to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name="salesorder",
            name="confirmed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="salesinvoice",
            name="posted_by",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_sales_invoices", to=settings.AUTH_USER_MODEL),
        ),
    ]
