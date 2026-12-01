from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0029_eos_accounting_links"),
    ]

    operations = [
        migrations.AddField(
            model_name="payrollcomponent",
            name="pay_during_unpaid_leave",
            field=models.BooleanField(
                default=False,
                help_text="يُستخدم للاستحقاقات التي تستمر وفق سياسة الشركة أثناء الإجازة بدون راتب.",
                verbose_name="يصرف أثناء الإجازة بدون راتب",
            ),
        ),
    ]
