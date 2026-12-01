from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0026_business_trip_settlement_accounting"),
    ]

    operations = [
        migrations.AddField(
            model_name="employeebusinesstrip",
            name="exchange_rate_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
