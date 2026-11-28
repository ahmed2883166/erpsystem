from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0012_activity_scoped_account_roles"),
        ("companies", "0008_company_multi_activity"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccountPeriodBalance",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("period_start", models.DateField()),
                ("source_type", models.CharField(
                    choices=[
                        ("manual", "يدوي"), ("sales", "مبيعات"), ("purchases", "مشتريات"),
                        ("payroll", "مرتبات"), ("inventory", "مخزون"), ("assets", "أصول ثابتة"),
                        ("opening", "افتتاحي"), ("closing", "إقفال"),
                        ("fx_revaluation", "إعادة تقييم عملة"),
                    ],
                    max_length=16,
                )),
                ("debit_total", models.DecimalField(decimal_places=4, default=0, max_digits=24)),
                ("credit_total", models.DecimalField(decimal_places=4, default=0, max_digits=24)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("account", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="period_balances", to="accounting.chartofaccount",
                )),
                ("branch", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="account_period_balances", to="companies.branch",
                )),
                ("company", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="account_period_balances", to="companies.company",
                )),
            ],
            options={
                "verbose_name": "رصيد حساب مجمع شهري",
                "verbose_name_plural": "الأرصدة الحسابية المجمعة شهريًا",
                "indexes": [
                    models.Index(
                        fields=["company", "period_start", "branch", "account"],
                        name="acct_period_balance_lookup_idx",
                    ),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("company", "branch", "account", "period_start", "source_type"),
                        name="uq_acct_period_balance_scope",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("debit_total__gte", 0), ("credit_total__gte", 0)),
                        name="ck_acct_period_balance_nonnegative",
                    ),
                ],
            },
        ),
    ]
