from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from companies.models import Branch, Company, Currency
from hr.models import Employee, Department, JobGrade, JobPosition, RecruitmentRequest, RecruitmentCandidate
from hr.serializers import (
    JobPositionSerializer, RecruitmentRequestSerializer,
    RecruitmentCandidateSerializer, RecruitmentOfferSerializer,
)


class RecruitmentWorkflowTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="HR-RECRUIT", name_ar="شركة التوظيف",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.department = Department.objects.create(
            company=self.company, code="OPS", name_ar="العمليات",
        )
        self.position = JobPosition.objects.create(
            company=self.company, code="OPS-MGR", name_ar="مدير عمليات",
            department=self.department, job_level="L3", approved_headcount=2,
        )

    def test_job_grade_rejects_inverted_salary_range(self):
        grade = JobGrade(
            company=self.company, code="G3", name_ar="الدرجة الثالثة",
            min_salary=Decimal("15000"), max_salary=Decimal("10000"),
        )
        with self.assertRaises(ValidationError):
            grade.full_clean()

    def test_position_rejects_grade_from_another_company(self):
        other = Company.objects.create(
            code="HR-GRADE-OTHER", name_ar="شركة درجة أخرى", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        grade = JobGrade.objects.create(company=other, code="G1", name_ar="درجة أولى")
        self.position.grade = grade
        with self.assertRaises(Exception):
            self.position.full_clean()

    def test_department_rejects_parent_from_another_company(self):
        other = Company.objects.create(
            code="HR-DEPT-OTHER", name_ar="شركة إدارة أخرى", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        parent = Department.objects.create(company=other, code="PARENT", name_ar="إدارة أخرى")
        self.department.parent = parent
        with self.assertRaises(Exception):
            self.department.full_clean()

    def test_position_reports_approved_capacity_and_vacancies(self):
        Employee.objects.create(
            company=self.company, code="EMP-001", full_name_ar="موظف حالي",
            branch=self.branch, department=self.department, position=self.position,
            hire_date=date(2024, 1, 1), basic_salary=Decimal("10000"), currency=self.currency,
        )
        data = JobPositionSerializer(self.position).data
        self.assertEqual(data["approved_headcount"], 2)
        self.assertEqual(data["active_employee_count"], 1)
        self.assertEqual(data["vacancies"], 1)

    def test_recruitment_request_rejects_cross_company_branch(self):
        other = Company.objects.create(
            code="HR-OTHER", name_ar="شركة أخرى", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        other_branch = Branch.objects.create(
            company=other, code="OTHER", name_ar="فرع آخر", is_head_office=True,
        )
        serializer = RecruitmentRequestSerializer(data={
            "company": self.company.pk, "branch": other_branch.pk,
            "position": self.position.pk, "headcount": 1,
            "justification": "احتياج تشغيلي",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("branch", serializer.errors)

    def test_recruitment_request_requires_positive_headcount(self):
        serializer = RecruitmentRequestSerializer(data={
            "company": self.company.pk, "branch": self.branch.pk,
            "position": self.position.pk, "headcount": 0,
            "justification": "احتياج تشغيلي",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("headcount", serializer.errors)

    def test_candidate_cannot_be_added_before_request_approval(self):
        request = RecruitmentRequest.objects.create(
            company=self.company, branch=self.branch, department=self.department,
            position=self.position, headcount=1, justification="احتياج معتمد لاحقًا",
        )
        serializer = RecruitmentCandidateSerializer(data={
            "request": request.pk, "full_name": "مرشح اختبار",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("request", serializer.errors)

    def test_candidate_can_be_added_only_after_request_approval(self):
        request = RecruitmentRequest.objects.create(
            company=self.company, branch=self.branch, department=self.department,
            position=self.position, headcount=1, justification="احتياج تشغيلي",
            status=RecruitmentRequest.Status.APPROVED,
        )
        serializer = RecruitmentCandidateSerializer(data={
            "request": request.pk, "full_name": "مرشح اختبار",
            "email": "candidate@example.com",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
        candidate = serializer.save()
        self.assertEqual(candidate.request_id, request.pk)

    def test_offer_must_use_company_base_currency(self):
        request = RecruitmentRequest.objects.create(
            company=self.company, branch=self.branch, department=self.department,
            position=self.position, headcount=1, justification="احتياج تشغيلي",
            status=RecruitmentRequest.Status.APPROVED,
        )
        candidate = RecruitmentCandidate.objects.create(
            request=request, full_name="مرشح مؤهل",
            stage=RecruitmentCandidate.Stage.INTERVIEW,
        )
        sar = Currency.objects.create(code="SAR", name_ar="ريال سعودي")
        serializer = RecruitmentOfferSerializer(data={
            "candidate": candidate.pk, "salary": "15000",
            "currency": sar.pk, "contract_type": "fixed",
            "proposed_start_date": "2027-01-01",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("currency", serializer.errors)

    def test_offer_validity_can_end_before_proposed_start_date(self):
        request = RecruitmentRequest.objects.create(
            company=self.company, branch=self.branch, department=self.department,
            position=self.position, headcount=1, justification="احتياج تشغيلي",
            status=RecruitmentRequest.Status.APPROVED,
        )
        candidate = RecruitmentCandidate.objects.create(
            request=request, full_name="مرشح مؤهل",
            stage=RecruitmentCandidate.Stage.INTERVIEW,
        )
        serializer = RecruitmentOfferSerializer(data={
            "candidate": candidate.pk, "salary": "15000",
            "currency": self.currency.pk, "contract_type": "fixed",
            "proposed_start_date": "2027-02-01", "expires_on": "2027-01-15",
        })
        self.assertTrue(serializer.is_valid(), serializer.errors)
