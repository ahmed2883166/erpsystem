from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from companies.models import Company, CompanyMembership, Currency
from .models import Supplier


class SupplierApiTests(APITestCase):
    def setUp(self):
        currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(code="SUP", name_ar="شركة الموردين", country="EG", activity="commercial", base_currency=currency)
        self.other_company = Company.objects.create(code="SUP2", name_ar="شركة أخرى", country="SA", activity="service", base_currency=currency)
        self.user = get_user_model().objects.create_user(username="supplier_accountant", password="test-password")
        CompanyMembership.objects.create(user=self.user, company=self.company, role="accountant", all_branches=True)
        self.client.force_authenticate(self.user)

    def test_supplier_list_is_company_scoped(self):
        own = Supplier.objects.create(company=self.company, code="S-001", name_ar="مورد الشركة")
        hidden = Supplier.objects.create(company=self.other_company, code="S-001", name_ar="مورد آخر")
        response = self.client.get("/api/purchases/suppliers/")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.data]
        self.assertEqual(ids, [own.pk])
        self.assertNotIn(hidden.pk, ids)

    def test_accountant_can_create_supplier(self):
        response = self.client.post("/api/purchases/suppliers/", {
            "company": self.company.pk, "code": " s-002 ", "name_ar": "مورد جديد",
            "supplier_type": "company", "credit_limit": "10000.00", "payment_terms_days": 30,
        }, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertTrue(Supplier.objects.filter(company=self.company, code="S-002").exists())

    def test_duplicate_tax_number_is_rejected_within_company(self):
        Supplier.objects.create(
            company=self.company, code="S-TAX-1", name_ar="مورد قائم",
            tax_number="123456789",
        )
        response = self.client.post("/api/purchases/suppliers/", {
            "company": self.company.pk, "code": "S-TAX-2", "name_ar": "مورد مكرر",
            "tax_number": " 123456789 ",
        }, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("tax_number", response.data)

    def test_same_tax_number_is_allowed_in_another_company(self):
        Supplier.objects.create(
            company=self.other_company, code="S-TAX-OTHER", name_ar="مورد شركة أخرى",
            tax_number="123456789",
        )
        response = self.client.post("/api/purchases/suppliers/", {
            "company": self.company.pk, "code": "S-TAX-3", "name_ar": "مورد الشركة",
            "tax_number": "123456789",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)

    def test_purchasing_roles_can_create_and_update_suppliers(self):
        for role in ("purchasing_manager", "purchasing_officer"):
            user = get_user_model().objects.create_user(username=f"supplier_{role}", password="test-password")
            CompanyMembership.objects.create(user=user, company=self.company, role=role, all_branches=True)
            self.client.force_authenticate(user)
            created = self.client.post("/api/purchases/suppliers/", {"company": self.company.pk, "code": f"S-{role}", "name_ar": "مورد مشتريات"}, format="json")
            self.assertEqual(created.status_code, 201, created.data)
            updated = self.client.patch(f"/api/purchases/suppliers/{created.data['id']}/", {"name_ar": "مورد مشتريات محدث"}, format="json")
            self.assertEqual(updated.status_code, 200, updated.data)
            self.assertEqual(updated.data["name_ar"], "مورد مشتريات محدث")

    def test_supplier_list_supports_opt_in_server_pagination(self):
        for index in range(3):
            Supplier.objects.create(company=self.company, code=f"S-PAGE-{index}", name_ar=f"مورد صفحة {index}")
        response = self.client.get(f"/api/purchases/suppliers/?company={self.company.pk}&page=1&page_size=2")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 3)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertIsNotNone(response.data["next"])

    def test_viewer_cannot_create_supplier(self):
        viewer = get_user_model().objects.create_user(username="supplier_viewer", password="test-password")
        CompanyMembership.objects.create(user=viewer, company=self.company, role="viewer", all_branches=True)
        self.client.force_authenticate(viewer)
        response = self.client.post("/api/purchases/suppliers/", {
            "company": self.company.pk, "code": "S-003", "name_ar": "غير مسموح",
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Supplier.objects.filter(company=self.company, code="S-003").exists())

    def test_supplier_cannot_be_created_in_unassigned_company(self):
        response = self.client.post("/api/purchases/suppliers/", {
            "company": self.other_company.pk, "code": "S-004", "name_ar": "شركة أخرى",
        }, format="json")
        self.assertEqual(response.status_code, 403)

    def test_supplier_can_be_updated_and_deactivated_without_deleting_history(self):
        supplier = Supplier.objects.create(
            company=self.company, code="S-EDIT", name_ar="مورد قبل التعديل"
        )
        updated = self.client.patch(
            f"/api/purchases/suppliers/{supplier.pk}/",
            {"name_ar": "مورد بعد التعديل", "is_active": False},
            format="json",
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data["name_ar"], "مورد بعد التعديل")
        self.assertFalse(updated.data["is_active"])
        supplier.refresh_from_db()
        self.assertFalse(supplier.is_active)
        deleted = self.client.delete(f"/api/purchases/suppliers/{supplier.pk}/")
        self.assertEqual(deleted.status_code, 403, getattr(deleted, "data", None))
        self.assertTrue(Supplier.objects.filter(pk=supplier.pk).exists())
