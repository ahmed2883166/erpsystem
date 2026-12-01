from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0030_payrollcomponent_unpaid_leave_eligibility"),
    ]

    operations = [
        migrations.AddField(
            model_name="payrollruleset",
            name="retirement_age",
            field=models.PositiveSmallIntegerField(
                choices=[(60, "60 سنة"), (61, "61 سنة")],
                default=60,
                verbose_name="سن التقاعد المعتمد",
            ),
        ),
        migrations.AddConstraint(
            model_name="payrollruleset",
            constraint=models.CheckConstraint(
                condition=models.Q(retirement_age__in=(60, 61)),
                name="ck_hr_ruleset_retirement_age",
            ),
        ),
    ]
