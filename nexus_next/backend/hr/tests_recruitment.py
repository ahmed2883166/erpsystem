from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from companies.models import Branch, Company, CompanyMembership, Currency
from rest_framework.test import APIClient
from hr.models import Employee, Department, JobGrade, JobPosition, RecruitmentRequest, RecruitmentCandidate
from hr.serializers import (
    JobPositionSerializer, RecruitmentRequestSerializer,
    RecruitmentCandidateSerializer, RecruitmentInterviewSerializer, RecruitmentOfferSerializer,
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

    def test_vacancies_subtract_unfilled_approved_recruitment_reservations(self):
        RecruitmentRequest.objects.create(
            company=self.company, branch=self.branch, department=self.department,
            position=self.position, headcount=2, justification="احتياج معتمد",
            status=RecruitmentRequest.Status.APPROVED,
        )
        data = JobPositionSerializer(self.position).data
        self.assertEqual(data["vacancies"], 0)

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

    def test_interview_score_must_be_between_zero_and_one_hundred(self):
        request = RecruitmentRequest.objects.create(
            company=self.company, branch=self.branch, department=self.department,
            position=self.position, headcount=1, justification="احتياج تشغيلي",
            status=RecruitmentRequest.Status.APPROVED,
        )
        candidate = RecruitmentCandidate.objects.create(request=request, full_name="مرشح مقابلة")
        serializer = RecruitmentInterviewSerializer(data={
            "candidate": candidate.pk, "scheduled_at": "2027-01-01T10:00:00Z",
            "score": "101", "result": "passed",
        })
        self.assertFalse(serializer.is_valid())
        self.assertIn("score", serializer.errors)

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

    @override_settings(
        FIELD_ENCRYPTION_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        FIELD_HASH_KEY="admrail-test-recruitment-hash-key",
    )
    def test_approved_offer_hires_employee_with_contract_and_history_atomically(self):
        user = get_user_model().objects.create_user(username="hr-recruitment-admin", password="test-password")
        CompanyMembership.objects.create(
            user=user, company=self.company, role=CompanyMembership.Role.ADMIN, all_branches=True,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        request_response = client.post("/api/hr/recruitment-requests/", {
            "company": self.company.pk, "branch": self.branch.pk,
            "department": self.department.pk, "position": self.position.pk,
            "headcount": 1, "justification": "توسعة فريق العمليات",
        }, format="json")
        self.assertEqual(request_response.status_code, 201, request_response.data)
        request_id = request_response.data["id"]
        self.assertEqual(client.post(f"/api/hr/recruitment-requests/{request_id}/submit/").status_code, 200)
        approved = client.post(f"/api/hr/recruitment-requests/{request_id}/approve/")
        self.assertEqual(approved.status_code, 200, approved.data)

        candidate_response = client.post("/api/hr/recruitment-candidates/", {
            "request": request_id, "full_name": "مرشح مقبول",
            "email": "hire@example.com", "phone": "01000000000",
        }, format="json")
        self.assertEqual(candidate_response.status_code, 201, candidate_response.data)
        candidate_id = candidate_response.data["id"]
        self.assertEqual(client.post(f"/api/hr/recruitment-candidates/{candidate_id}/advance/", {"stage": "screening"}, format="json").status_code, 200)
        self.assertEqual(client.post(f"/api/hr/recruitment-candidates/{candidate_id}/advance/", {"stage": "interview"}, format="json").status_code, 200)

        offer_response = client.post("/api/hr/recruitment-offers/", {
            "candidate": candidate_id, "salary": "15000",
            "currency": self.currency.pk, "contract_type": "fixed",
            "proposed_start_date": "2027-01-01", "contract_end_date": "2027-12-31",
        }, format="json")
        self.assertEqual(offer_response.status_code, 201, offer_response.data)
        offer_id = offer_response.data["id"]
        self.assertEqual(client.post(f"/api/hr/recruitment-offers/{offer_id}/send/").status_code, 200)
        self.assertEqual(client.post(f"/api/hr/recruitment-offers/{offer_id}/accept/").status_code, 200)
        hired = client.post(f"/api/hr/recruitment-offers/{offer_id}/hire/")
        self.assertEqual(hired.status_code, 201, hired.data)

        employee = Employee.objects.get(pk=hired.data["employee_id"])
        self.assertEqual(employee.full_name_ar, "مرشح مقبول")
        self.assertEqual(employee.basic_salary, Decimal("15000"))
        self.assertEqual(employee.contract_end_date, date(2027, 12, 31))
        self.assertTrue(employee.contracts.filter(reference=f"REC-OFFER-{offer_id}", status="active", end_date=date(2027, 12, 31)).exists())
        self.assertTrue(employee.salary_history.filter(new_salary=Decimal("15000")).exists())
        self.assertTrue(employee.employment_events.filter(event_type="hired").exists())
        self.assertEqual(RecruitmentCandidate.objects.get(pk=candidate_id).employee_id, employee.pk)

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
