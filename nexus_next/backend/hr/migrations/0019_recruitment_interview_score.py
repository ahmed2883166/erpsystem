from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0018_job_grades_department_hierarchy"),
    ]

    operations = [
        migrations.AddField(
            model_name="recruitmentinterview",
            name="score",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, verbose_name="درجة المقابلة من 100"),
        ),
        migrations.AddConstraint(
            model_name="recruitmentinterview",
            constraint=models.CheckConstraint(
                condition=models.Q(("score__isnull", True), models.Q(("score__gte", 0), ("score__lte", 100)), _connector="OR"),
                name="ck_hr_interview_score_range",
            ),
        ),
    ]
