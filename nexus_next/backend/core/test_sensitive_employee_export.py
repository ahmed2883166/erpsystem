from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from companies.models import Company, CompanyMembership, Currency
from core.custom_excel_export import CustomExcelExportView


class EmployeeSensitiveExportPermissionTests(TestCase):
    def setUp(self):
        currency = Currency.objects.get_or_create(
            code="EGP", defaults={"name_ar": "جنيه مصري"}
        )[0]
        self.company = Company.objects.create(
            code="SENSITIVE-EXPORT", name_ar="شركة اختبار تصدير البيانات",
            country="EG", activity="commercial", base_currency=currency,
        )
        self.user = get_user_model().objects.create_user(
            username="employee_export_accountant", password="test-password",
        )
        CompanyMembership.objects.create(
            user=self.user, company=self.company,
            role=CompanyMembership.Role.ACCOUNTANT, all_branches=True,
        )
        self.factory = APIRequestFactory()

    def _request(self, **params):
        request = self.factory.get("/api/exports/custom-excel/", params)
        force_authenticate(request, user=self.user)
        return CustomExcelExportView.as_view()(request)

    def test_employee_export_field_list_hides_sensitive_columns_without_permission(self):
        response = self._request(resource="employees", company=self.company.pk, mode="fields")
        self.assertEqual(response.status_code, 200)
        keys = {field["key"] for field in response.data["fields"]}
        self.assertTrue({"national_id", "insurance_number", "bank_account"}.isdisjoint(keys))

    def test_sensitive_employee_export_requires_explicit_permission(self):
        response = self._request(
            resource="employees", company=self.company.pk,
            fields="code,national_id", preview="1",
        )
        self.assertEqual(response.status_code, 403)

    def test_explicit_permission_restores_sensitive_export_columns(self):
        permission = Permission.objects.get(
            content_type__app_label="hr", codename="view_sensitive_employee_data",
        )
        self.user.user_permissions.add(permission)
        response = self._request(resource="employees", company=self.company.pk, mode="fields")
        self.assertEqual(response.status_code, 200)
        keys = {field["key"] for field in response.data["fields"]}
        self.assertTrue({"national_id", "insurance_number", "bank_account"}.issubset(keys))
