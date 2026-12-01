from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("hr", "0034_employeebenefit_employeeinsuranceevent"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(model_name="payrollcycle", name="calculated_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="calculated_payroll_cycles", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="payrollcycle", name="calculated_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="payrollcycle", name="reviewed_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="reviewed_payroll_cycles", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="payrollcycle", name="reviewed_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="payrollcycle", name="posted_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="posted_payroll_cycles", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="payrollcycle", name="posted_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="payrollcycle", name="payment_prepared_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="prepared_payroll_payments", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="payrollcycle", name="payment_prepared_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="payrollcycle", name="paid_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="paid_payroll_cycles", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="payrollcycle", name="paid_at", field=models.DateTimeField(blank=True, null=True)),
    ]
