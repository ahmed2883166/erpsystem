from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0012_encrypt_employee_sensitive_data"),
    ]

    operations = [
        migrations.AlterField(
            model_name="employee",
            name="bank_account_hash",
            field=models.CharField(blank=True, db_index=True, default="", editable=False, max_length=64),
        ),
        migrations.AlterField(
            model_name="employee",
            name="insurance_number_hash",
            field=models.CharField(blank=True, db_index=True, default="", editable=False, max_length=64),
        ),
    ]
