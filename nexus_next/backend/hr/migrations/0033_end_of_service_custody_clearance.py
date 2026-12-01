from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("hr", "0032_employee_birth_date"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="endofservicesettlement",
            name="custody_cleared",
            field=models.BooleanField(default=False, verbose_name="تم إخلاء العهدة"),
        ),
        migrations.AddField(
            model_name="endofservicesettlement",
            name="custody_clearance_notes",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="endofservicesettlement",
            name="custody_cleared_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="endofservicesettlement",
            name="custody_cleared_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="cleared_hr_custodies", to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
