from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0028_document_responsibility_actors"),
    ]

    operations = [
        migrations.AddField(model_name="salesquotationline", name="discount_reason", field=models.CharField(blank=True, max_length=300)),
        migrations.AddField(model_name="salesorderline", name="discount_reason", field=models.CharField(blank=True, max_length=300)),
        migrations.AddField(model_name="salesinvoiceline", name="discount_reason", field=models.CharField(blank=True, max_length=300)),
    ]
