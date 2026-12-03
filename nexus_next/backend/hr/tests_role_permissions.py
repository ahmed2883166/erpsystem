from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from companies.models import Branch, Company, CompanyMembership, Currency
from hr.models import Employee, EmployeeContract, PayrollCycle


class HRRoleAPIPermissionTests(TestCase):
    def setUp(self):
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(
            code="HR-ROLE-TEST", name_ar="شركة اختبار صلاحيات الموارد البشرية",
            country="EG", activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(
            company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True,
        )
        self.user_model = get_user_model()
        self.employee_user = self.user_model.objects.create_user(
            username="hr-role-employee", password="test-password",
        )
        self.employee = Employee.objects.create(
            company=self.company, code="HR-EMP-001", full_name_ar="موظف اختبار",
            branch=self.branch, hire_date=date(2020, 1, 1),
            basic_salary="8000", currency=self.currency, user=self.employee_user,
        )

    def client_for(self, role):
        user = self.user_model.objects.create_user(
            username=f"hr-role-access-{role}" if role == CompanyMembership.Role.EMPLOYEE else f"hr-role-{role}", password="test-password",
        )
        CompanyMembership.objects.create(
            user=user, company=self.company, role=role, all_branches=True,
        )
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    def test_accountant_module_denial_blocks_accounting_reads(self):
        client = self.client_for(CompanyMembership.Role.ACCOUNTANT)
        user = self.user_model.objects.get(username="hr-role-accountant")
        membership = CompanyMembership.objects.get(user=user, company=self.company)
        membership.module_denials = {"accounting": ["view"]}
        membership.save(update_fields=["module_denials"])
        response = client.get(f"/api/accounting/accounts/?company={self.company.pk}")
        self.assertEqual(response.status_code, 403)

    def test_hr_manager_module_denial_blocks_employee_scoped_reads(self):
        client = self.client_for(CompanyMembership.Role.HR_MANAGER)
        user = self.user_model.objects.get(username="hr-role-hr_manager")
        membership = CompanyMembership.objects.get(user=user, company=self.company)
        membership.module_denials = {"hr": ["view"]}
        membership.save(update_fields=["module_denials"])
        response = client.get(f"/api/hr/employees/?company={self.company.pk}")
        self.assertEqual(response.status_code, 403)

    def test_hr_officer_can_create_department(self):
        client = self.client_for(CompanyMembership.Role.HR_OFFICER)
        response = client.post("/api/hr/departments/", {
            "company": self.company.pk,
            "code": "HR-OPS",
            "name_ar": "شؤون العاملين",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)

    def test_payroll_officer_cannot_create_department(self):
        client = self.client_for(CompanyMembership.Role.PAYROLL_OFFICER)
        response = client.post("/api/hr/departments/", {
            "company": self.company.pk,
            "code": "PAY-OPS",
            "name_ar": "إدارة الرواتب",
        }, format="json")
        self.assertEqual(response.status_code, 403)

    def test_attendance_officer_can_record_attendance(self):
        client = self.client_for(CompanyMembership.Role.ATTENDANCE_OFFICER)
        profile = client.get(f"/api/hr/employees/{self.employee.pk}/")
        self.assertEqual(profile.status_code, 200, profile.data)
        self.assertNotIn("basic_salary", profile.data)
        response = client.post("/api/hr/attendance/", {
            "employee": self.employee.pk,
            "work_date": "2026-12-01",
            "status": "present",
            "worked_hours": "8",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)

    def test_hr_officer_employee_response_hides_compensation_and_bank_fields(self):
        client = self.client_for(CompanyMembership.Role.HR_OFFICER)
        response = client.get(f"/api/hr/employees/{self.employee.pk}/")
        self.assertEqual(response.status_code, 200, response.data)
        for field in ("basic_salary", "insurance_wage", "payment_method", "bank_name", "bank_account"):
            self.assertNotIn(field, response.data)
        list_response = client.get(f"/api/hr/employees/?company={self.company.pk}")
        self.assertEqual(list_response.status_code, 200, list_response.data)
        employee_rows = list_response.data["results"] if isinstance(list_response.data, dict) else list_response.data
        self.assertNotIn("basic_salary", employee_rows[0])

    def test_hr_officer_contract_list_hides_salary_snapshot(self):
        EmployeeContract.objects.create(
            employee=self.employee, reference="HR-CONTRACT-001",
            contract_type=Employee.ContractType.PERMANENT,
            start_date=date(2026, 1, 1), basic_salary_snapshot="8000",
            currency=self.currency,
        )
        client = self.client_for(CompanyMembership.Role.HR_OFFICER)
        response = client.get(f"/api/hr/employee-contracts/?company={self.company.pk}")
        self.assertEqual(response.status_code, 200, response.data)
        rows = response.data["results"] if isinstance(response.data, dict) else response.data
        self.assertNotIn("basic_salary_snapshot", rows[0])

    def test_payroll_officer_can_read_salary_but_cannot_edit_employee_master_data(self):
        client = self.client_for(CompanyMembership.Role.PAYROLL_OFFICER)
        read_response = client.get(f"/api/hr/employees/{self.employee.pk}/")
        self.assertEqual(read_response.status_code, 200, read_response.data)
        self.assertIn("basic_salary", read_response.data)
        list_response = client.get(f"/api/hr/employees/?company={self.company.pk}")
        self.assertEqual(list_response.status_code, 200, list_response.data)
        employee_rows = list_response.data["results"] if isinstance(list_response.data, dict) else list_response.data
        self.assertIn("basic_salary", employee_rows[0])
        write_response = client.patch(
            f"/api/hr/employees/{self.employee.pk}/",
            {"phone": "01000000000"},
            format="json",
        )
        self.assertEqual(write_response.status_code, 403)

    def test_attendance_officer_cannot_edit_employee_master_data(self):
        client = self.client_for(CompanyMembership.Role.ATTENDANCE_OFFICER)
        response = client.patch(
            f"/api/hr/employees/{self.employee.pk}/",
            {"phone": "01000000000"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_hr_manager_can_see_only_employee_login_memberships(self):
        client = self.client_for(CompanyMembership.Role.HR_MANAGER)
        employee_user = self.user_model.objects.create_user(
            username="hr-linked-employee", password="test-password",
        )
        CompanyMembership.objects.create(
            user=employee_user, company=self.company,
            role=CompanyMembership.Role.EMPLOYEE, all_branches=True,
        )
        response = client.get(f"/api/setup/memberships/?company={self.company.pk}")
        self.assertEqual(response.status_code, 200, response.data)
        rows = response.data["results"] if isinstance(response.data, dict) else response.data
        self.assertTrue(any(row["user"] == employee_user.pk and row["role"] == "employee" for row in rows))
        self.assertFalse(any(row["role"] == "accountant" for row in rows))

    def test_hr_manager_can_link_employee_role_account_to_profile(self):
        client = self.client_for(CompanyMembership.Role.HR_MANAGER)
        employee_user = self.user_model.objects.create_user(
            username="hr-linked-profile", password="test-password",
        )
        CompanyMembership.objects.create(
            user=employee_user, company=self.company,
            role=CompanyMembership.Role.EMPLOYEE, all_branches=True,
        )
        response = client.post("/api/hr/employees/", {
            "company": self.company.pk,
            "user": employee_user.pk,
            "code": "HR-EMP-LINK",
            "full_name_ar": "موظف مرتبط بحساب",
            "branch": self.branch.pk,
            "hire_date": "2026-12-01",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Employee.objects.get(pk=response.data["id"]).user_id, employee_user.pk)

    def test_payroll_officer_cannot_post_accounting_payroll_entry(self):
        cycle = PayrollCycle.objects.create(
            company=self.company,
            period_start=date(2026, 12, 1),
            period_end=date(2026, 12, 31),
            payment_date=date(2026, 12, 31),
        )
        client = self.client_for(CompanyMembership.Role.PAYROLL_OFFICER)
        response = client.post(f"/api/hr/payroll-cycles/{cycle.pk}/post/", {}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_hr_manager_can_approve_payroll_but_cannot_post_it(self):
        cycle = PayrollCycle.objects.create(
            company=self.company,
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            payment_date=date(2026, 11, 30),
            status=PayrollCycle.Status.REVIEW,
        )
        client = self.client_for(CompanyMembership.Role.HR_MANAGER)
        approval = client.post(f"/api/hr/payroll-cycles/{cycle.pk}/approve/", {}, format="json")
        self.assertEqual(approval.status_code, 200, approval.data)
        posting = client.post(f"/api/hr/payroll-cycles/{cycle.pk}/post/", {}, format="json")
        self.assertEqual(posting.status_code, 403)

    def test_warehouse_clerk_cannot_read_hr_module(self):
        client = self.client_for(CompanyMembership.Role.WAREHOUSE_CLERK)
        response = client.get(f"/api/hr/employees/?company={self.company.pk}")
        self.assertEqual(response.status_code, 403)

    def test_hr_roles_cannot_read_accounting_or_treasury_modules(self):
        client = self.client_for(CompanyMembership.Role.HR_MANAGER)
        accounting = client.get(f"/api/accounting/accounts/?company={self.company.pk}")
        treasury = client.get(f"/api/treasury/accounts/?company={self.company.pk}")
        self.assertEqual(accounting.status_code, 403)
        self.assertEqual(treasury.status_code, 403)

    def test_employee_role_cannot_read_sales_or_purchasing_modules(self):
        client = self.client_for(CompanyMembership.Role.EMPLOYEE)
        sales = client.get(f"/api/sales-documents/invoices/?company={self.company.pk}")
        purchasing = client.get(f"/api/purchasing/orders/?company={self.company.pk}")
        self.assertEqual(sales.status_code, 403)
        self.assertEqual(purchasing.status_code, 403)

    def test_hr_auditor_is_read_only(self):
        client = self.client_for(CompanyMembership.Role.HR_AUDITOR)
        read_response = client.get("/api/hr/departments/?company=" + str(self.company.pk))
        self.assertEqual(read_response.status_code, 200)
        write_response = client.post("/api/hr/departments/", {
            "company": self.company.pk,
            "code": "AUDIT-OPS",
            "name_ar": "مراجعة",
        }, format="json")
        self.assertEqual(write_response.status_code, 403)

    def test_employee_can_submit_only_their_own_leave_request(self):
        CompanyMembership.objects.create(
            user=self.employee_user, company=self.company,
            role=CompanyMembership.Role.EMPLOYEE, all_branches=True,
        )
        client = APIClient()
        client.force_authenticate(user=self.employee_user)
        profile_response = client.get(f"/api/hr/employees/?company={self.company.pk}")
        self.assertEqual(profile_response.status_code, 200, profile_response.data)
        profile_rows = profile_response.data["results"] if isinstance(profile_response.data, dict) else profile_response.data
        self.assertEqual([row["id"] for row in profile_rows], [self.employee.pk])
        self.assertIn("basic_salary", profile_rows[0])
        payslips = client.get(f"/api/hr/payroll-cycles/my-payslips/?company={self.company.pk}")
        self.assertEqual(payslips.status_code, 200, payslips.data)
        self.assertEqual(payslips.data, [])
        response = client.post("/api/hr/leave-requests/", {
            "employee": self.employee.pk,
            "kind": "annual",
            "start_date": "2026-12-10",
            "end_date": "2026-12-10",
            "days": "1",
            "reason": "طلب إجازة",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        other_employee = Employee.objects.create(
            company=self.company, code="HR-EMP-002", full_name_ar="موظف آخر",
            branch=self.branch, hire_date=date(2020, 1, 1), basic_salary="7000", currency=self.currency,
        )
        other_response = client.post("/api/hr/leave-requests/", {
            "employee": other_employee.pk, "kind": "annual",
            "start_date": "2026-12-11", "end_date": "2026-12-11",
            "days": "1", "reason": "محاولة لطلب إجازة لموظف آخر",
        }, format="json")
        self.assertEqual(other_response.status_code, 403)


    def test_hr_manager_can_create_least_privilege_login_for_unlinked_employee(self):
        employee = Employee.objects.create(
            company=self.company, code="HR-EMP-NO-LOGIN",
            full_name_ar="موظف بدون حساب", branch=self.branch,
            hire_date=date(2026, 1, 1), basic_salary="7000",
            currency=self.currency,
        )
        client = self.client_for(CompanyMembership.Role.HR_MANAGER)
        response = client.post(
            f"/api/hr/employees/{employee.pk}/create-login/",
            {
                "username": "new-hr-employee",
                "email": "new-hr-employee@example.test",
                "password": "Strong-Employee-Password-2026!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        employee.refresh_from_db()
        self.assertIsNotNone(employee.user_id)
        membership = CompanyMembership.objects.get(user_id=employee.user_id, company=self.company)
        self.assertEqual(membership.role, CompanyMembership.Role.EMPLOYEE)
        self.assertFalse(membership.all_branches)
        self.assertEqual(list(membership.branches.values_list("pk", flat=True)), [self.branch.pk])

    def test_hr_officer_cannot_create_employee_login(self):
        employee = Employee.objects.create(
            company=self.company, code="HR-EMP-RESTRICTED",
            full_name_ar="موظف اختبار", branch=self.branch,
            hire_date=date(2026, 1, 1), basic_salary="7000",
            currency=self.currency,
        )
        client = self.client_for(CompanyMembership.Role.HR_OFFICER)
        response = client.post(
            f"/api/hr/employees/{employee.pk}/create-login/",
            {
                "username": "restricted-hr-employee",
                "email": "",
                "password": "Strong-Employee-Password-2026!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        employee.refresh_from_db()
        self.assertIsNone(employee.user_id)
