from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0019_accrual_installment_fiscal_year"),
    ]

    operations = [
        migrations.AlterField(
            model_name="accountperiodbalance",
            name="source_type",
            field=models.CharField(
                choices=[
                    ("manual", "يدوي"),
                    ("accrual", "تسوية دورية"),
                    ("sales", "مبيعات"),
                    ("purchases", "مشتريات"),
                    ("payroll", "مرتبات"),
                    ("inventory", "مخزون"),
                    ("assets", "أصول ثابتة"),
                    ("opening", "افتتاحي"),
                    ("closing", "إقفال"),
                    ("fx_revaluation", "إعادة تقييم عملة"),
                ],
                max_length=16,
            ),
        ),
    ]
