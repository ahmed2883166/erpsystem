from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("companies", "0003_companymembership_branch_scope"),
        ("hr", "0015_employee_profile_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="jobposition",
            name="job_level",
            field=models.CharField(blank=True, max_length=80, verbose_name="الدرجة / المستوى الوظيفي"),
        ),
        migrations.AddField(
            model_name="jobposition",
            name="description",
            field=models.TextField(blank=True, verbose_name="الوصف الوظيفي"),
        ),
        migrations.AddField(
            model_name="jobposition",
            name="approved_headcount",
            field=models.PositiveIntegerField(default=0, verbose_name="العدد المعتمد"),
        ),
        migrations.CreateModel(
            name="RecruitmentRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("headcount", models.PositiveIntegerField(default=1)),
                ("justification", models.TextField()),
                ("target_date", models.DateField(blank=True, null=True)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("pending", "بانتظار الاعتماد"), ("approved", "معتمد"), ("rejected", "مرفوض"), ("closed", "مغلق")], default="draft", max_length=12)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("approved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_recruitment_requests_approved", to=settings.AUTH_USER_MODEL)),
                ("branch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="hr_recruitment_requests", to="companies.branch")),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.company")),
                ("department", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="hr.department")),
                ("position", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="recruitment_requests", to="hr.jobposition")),
                ("requested_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="hr_recruitment_requests_created", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-created_at",), "indexes": [models.Index(fields=["company", "status", "branch"], name="hr_recruit_scope_idx")]},
        ),
        migrations.CreateModel(
            name="RecruitmentCandidate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("full_name", models.CharField(max_length=180)),
                ("email", models.EmailField(blank=True, max_length=254)),
                ("phone", models.CharField(blank=True, max_length=40)),
                ("source", models.CharField(blank=True, max_length=80)),
                ("cv_reference", models.CharField(blank=True, max_length=500)),
                ("stage", models.CharField(choices=[("applied", "تقديم"), ("screening", "فرز أولي"), ("interview", "مقابلة"), ("offer", "عرض وظيفي"), ("hired", "تم التعيين"), ("rejected", "مرفوض"), ("withdrawn", "انسحب")], default="applied", max_length=12)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("request", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="candidates", to="hr.recruitmentrequest")),
            ],
            options={"ordering": ("-created_at",), "indexes": [models.Index(fields=["request", "stage"], name="hr_candidate_stage_idx")]},
        ),
        migrations.CreateModel(
            name="RecruitmentInterview",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("scheduled_at", models.DateTimeField()),
                ("result", models.CharField(choices=[("scheduled", "مجدولة"), ("passed", "اجتاز"), ("failed", "لم يجتز"), ("on_hold", "معلق")], default="scheduled", max_length=12)),
                ("feedback", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("candidate", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="interviews", to="hr.recruitmentcandidate")),
                ("interviewer", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("-scheduled_at",)},
        ),
        migrations.CreateModel(
            name="RecruitmentOffer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("salary", models.DecimalField(decimal_places=4, max_digits=18)),
                ("contract_type", models.CharField(choices=[("permanent", "دائم"), ("fixed", "محدد المدة"), ("temporary", "مؤقت"), ("part_time", "دوام جزئي")], max_length=16)),
                ("proposed_start_date", models.DateField()),
                ("expires_on", models.DateField(blank=True, null=True)),
                ("status", models.CharField(choices=[("draft", "مسودة"), ("sent", "مرسل"), ("accepted", "مقبول"), ("declined", "مرفوض"), ("expired", "منتهي")], default="draft", max_length=12)),
                ("accepted_at", models.DateTimeField(blank=True, null=True)),
                ("notes", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("candidate", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="offer", to="hr.recruitmentcandidate")),
                ("currency", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="companies.currency")),
            ],
        ),
    ]
