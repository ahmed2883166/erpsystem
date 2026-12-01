from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from companies.models import Branch, Company, CompanyMembership, Currency
from inventory.models import Product, UnitOfMeasure, Warehouse
from suppliers.models import Supplier


class PurchaseRFQWorkflowTests(APITestCase):
    def setUp(self):
        currency = Currency.objects.create(code="EGP", name_ar="جنيه مصري")
        self.company = Company.objects.create(code="RFQ", name_ar="شركة عروض", country="EG", activity="commercial", base_currency=currency)
        self.branch = Branch.objects.create(company=self.company, code="MAIN", name_ar="الرئيسي", is_head_office=True)
        self.warehouse = Warehouse.objects.create(company=self.company, branch=self.branch, code="WH1", name_ar="المخزن الرئيسي")
        self.user = get_user_model().objects.create_user(username="rfq-buyer", password="test-password")
        self.manager = get_user_model().objects.create_user(username="rfq-manager", password="test-password")
        CompanyMembership.objects.create(user=self.user, company=self.company, role="accountant", all_branches=True)
        CompanyMembership.objects.create(user=self.manager, company=self.company, role="admin", all_branches=True)
        self.client.force_authenticate(self.user)
        self.unit = UnitOfMeasure.objects.create(company=self.company, code="PCS", name_ar="قطعة")
        self.product = Product.objects.create(company=self.company, unit=self.unit, code="RFQ-1", name_ar="صنف منافسة", purchase_price=Decimal("10"))
        self.supplier_a = Supplier.objects.create(company=self.company, code="RFQ-S1", name_ar="مورد أ")
        self.supplier_b = Supplier.objects.create(company=self.company, code="RFQ-S2", name_ar="مورد ب")
        self.supplier_c = Supplier.objects.create(company=self.company, code="RFQ-S3", name_ar="مورد ج")

    def test_rfq_invite_receive_compare_and_award(self):
        today = timezone.localdate()
        issue_date = today.isoformat()
        closing_date = (today + timedelta(days=1)).isoformat()
        quotation_valid_until = (today + timedelta(days=14)).isoformat()
        requisition = self.client.post("/api/purchasing/requisitions/", {
            "company": self.company.pk,
            "request_number": "REQ-RFQ-001",
            "request_date": issue_date,
            "required_date": closing_date,
            "department": "المخازن",
            "purpose": "طلب احتياج سيتم طرحه للمنافسة",
            "lines": [{
                "product": self.product.pk,
                "requested_quantity": "5",
                "estimated_unit_price": "10",
            }],
        }, format="json")
        self.assertEqual(requisition.status_code, 201, requisition.data)
        requisition_id = requisition.data["id"]
        submitted = self.client.post(
            f"/api/purchasing/requisitions/{requisition_id}/submit/", {}, format="json"
        )
        self.assertEqual(submitted.status_code, 200, submitted.data)
        self.client.force_authenticate(self.manager)
        reviewed = self.client.post(
            f"/api/purchasing/requisitions/{requisition_id}/review/",
            {"decision": "approve", "note": "احتياج معتمد للمنافسة"}, format="json",
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.data)
        self.client.force_authenticate(self.user)

        mismatched_rfq = self.client.post("/api/purchasing/rfqs/", {
            "company": self.company.pk,
            "source_requisition": requisition_id,
            "rfq_number": "RFQ-INVALID-001",
            "issue_date": issue_date,
            "closing_date": closing_date,
            "invited_suppliers": [self.supplier_a.pk, self.supplier_b.pk, self.supplier_c.pk],
            "lines": [{"product": self.product.pk, "quantity": "4"}],
        }, format="json")
        self.assertEqual(mismatched_rfq.status_code, 400, mismatched_rfq.data)

        created = self.client.post("/api/purchasing/rfqs/", {
            "company": self.company.pk,
            "source_requisition": requisition_id,
            "rfq_number": "RFQ-2026-001",
            "issue_date": issue_date,
            "closing_date": closing_date,
            "terms": "التوريد للمخزن الرئيسي",
            "invited_suppliers": [self.supplier_a.pk, self.supplier_b.pk, self.supplier_c.pk],
            "lines": [{"product": self.product.pk, "quantity": "5"}],
        }, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        rfq_id = created.data["id"]
        rfq_line_id = created.data["line_items"][0]["id"]
        opened = self.client.post(f"/api/purchasing/rfqs/{rfq_id}/open/", {}, format="json")
        self.assertEqual(opened.status_code, 200, opened.data)

        quote_a = self.client.post("/api/purchasing/quotations/", {
            "rfq": rfq_id, "supplier": self.supplier_a.pk, "quotation_number": "A-001",
            "quotation_date": issue_date, "valid_until": quotation_valid_until,
            "delivery_days": 7, "payment_terms": "30 يوم",
            "lines": [{"rfq_line": rfq_line_id, "unit_price": "12", "discount_percent": "5", "tax_rate": "14"}],
        }, format="json")
        self.assertEqual(quote_a.status_code, 201, quote_a.data)
        quote_b = self.client.post("/api/purchasing/quotations/", {
            "rfq": rfq_id, "supplier": self.supplier_b.pk, "quotation_number": "B-001",
            "quotation_date": issue_date, "valid_until": quotation_valid_until,
            "delivery_days": 3, "payment_terms": "نقدي",
            "lines": [{"rfq_line": rfq_line_id, "unit_price": "13", "discount_percent": "0", "tax_rate": "14"}],
        }, format="json")
        self.assertEqual(quote_b.status_code, 201, quote_b.data)
        self.assertEqual(quote_a.data["grand_total"], "64.9800")
        self.client.force_authenticate(self.manager)
        awarded = self.client.post(f"/api/purchasing/rfqs/{rfq_id}/award/", {
            "quotation": quote_a.data["id"], "reason": "أفضل تكلفة إجمالية مع شروط سداد مناسبة"
        }, format="json")
        self.assertEqual(awarded.status_code, 200, awarded.data)
        self.assertEqual(awarded.data["status"], "awarded")
        self.assertEqual(awarded.data["awarded_quotation"], quote_a.data["id"])
        self.client.force_authenticate(self.user)
        late_quote = self.client.post("/api/purchasing/quotations/", {
            "rfq": rfq_id, "supplier": self.supplier_c.pk, "quotation_number": "C-LATE",
            "quotation_date": issue_date, "valid_until": quotation_valid_until,
            "delivery_days": 5, "payment_terms": "30 يوم",
            "lines": [{"rfq_line": rfq_line_id, "unit_price": "11"}],
        }, format="json")
        self.assertEqual(late_quote.status_code, 400, late_quote.data)
        self.client.force_authenticate(self.manager)
        converted = self.client.post(f"/api/purchasing/rfqs/{rfq_id}/convert-award/", {
            "warehouse": self.warehouse.pk, "order_number": "PO-RFQ-001",
            "order_date": issue_date, "expected_date": closing_date,
        }, format="json")
        self.assertEqual(converted.status_code, 201, converted.data)
        order = self.client.get(f"/api/purchasing/orders/{converted.data['purchase_order_id']}/")
        self.assertEqual(order.status_code, 200, order.data)
        self.assertEqual(order.data["line_items"][0]["unit_price"], "11.4000")
        from purchasing.models import PurchaseRequisition
        saved_requisition = PurchaseRequisition.objects.get(pk=requisition_id)
        self.assertEqual(saved_requisition.status, PurchaseRequisition.Status.CONVERTED)
        self.assertEqual(saved_requisition.converted_order_id, order.data["id"])
        duplicate_requisition_conversion = self.client.post(
            f"/api/purchasing/requisitions/{requisition_id}/convert/",
            {"supplier": self.supplier_a.pk, "warehouse": self.warehouse.pk,
             "order_number": "PO-REQ-DUPLICATE", "order_date": issue_date},
            format="json",
        )
        self.assertEqual(duplicate_requisition_conversion.status_code, 400)
        second_award = self.client.post(f"/api/purchasing/rfqs/{rfq_id}/award/", {
            "quotation": quote_b.data["id"], "reason": "محاولة ترسية ثانية"
        }, format="json")
        self.assertEqual(second_award.status_code, 400)
