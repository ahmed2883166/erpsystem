import json
from datetime import date

from django.conf import settings

from django.contrib.auth import get_user_model
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.contrib.contenttypes.models import ContentType
from django.test import RequestFactory, TestCase
from django.db import connection, DatabaseError, transaction
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse, JsonResponse
from rest_framework.test import APIClient

from companies.models import Branch, Company, CompanyMembership, Currency
from hr.models import Employee
from types import SimpleNamespace
from decimal import Decimal

from .middleware import AuditTrailMiddleware, _safe_model_snapshot
from .models import AuditEvent


class AuditTrailMiddlewareTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="audit-user", password="test-password")
        self.currency = Currency.objects.create(code="EGP", name_ar="جنيه")
        self.company = Company.objects.create(
            code="AUDIT", name_ar="شركة التدقيق", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(company=self.company, code="01", name_ar="الفرع الرئيسي")
        self.factory = RequestFactory()

    def test_write_attempt_is_recorded_without_payload_or_query_string(self):
        def response(_request):
            return JsonResponse({"id": 73, "secret": "must-not-be-saved"}, status=201)

        middleware = AuditTrailMiddleware(response)
        request = self.factory.post(
            "/api/accounting/journal-entries/?token=private",
            data=json.dumps({"company": self.company.pk, "branch": self.branch.pk, "password": "private"}),
            content_type="application/json",
            HTTP_USER_AGENT="NEXUS test",
            REMOTE_ADDR="127.0.0.1",
        )
        request.user = self.user
        result = middleware(request)
        event = AuditEvent.objects.get()
        self.assertEqual(result.status_code, 201)
        self.assertEqual(event.actor, self.user)
        self.assertEqual(event.actor_username_snapshot, "audit-user")
        self.assertEqual(event.actor_name_snapshot, "audit-user")
        self.assertEqual(event.company, self.company)
        self.assertEqual(event.branch, self.branch)
        self.assertEqual(event.object_id, "73")
        self.assertEqual(event.action, AuditEvent.Action.CREATE)
        self.assertTrue(event.succeeded)
        self.assertEqual(event.resource, "accounting/journal-entries")
        self.assertNotIn("private", str(event.metadata))
        self.assertNotIn("secret", str(event.metadata))

    def test_audit_actor_snapshot_uses_employee_name_for_the_company(self):
        Employee.objects.create(
            company=self.company,
            code="AUDIT-EMP-01",
            full_name_ar="موظف التدقيق",
            branch=self.branch,
            hire_date=date(2026, 1, 1),
            basic_salary="5000",
            currency=self.currency,
            user=self.user,
        )
        middleware = AuditTrailMiddleware(
            lambda _request: JsonResponse({"id": 74}, status=201)
        )
        request = self.factory.post(
            "/api/accounting/journal-entries/",
            data=json.dumps({"company": self.company.pk}),
            content_type="application/json",
        )
        request.user = self.user
        middleware(request)

        event = AuditEvent.objects.get()
        self.assertEqual(event.actor_name_snapshot, "موظف التدقيق")
        self.assertEqual(event.actor_username_snapshot, self.user.get_username())

    def test_document_audit_captures_before_and_after_values(self):
        def update_branch(_request):
            Branch.objects.filter(pk=self.branch.pk).update(code="02")
            return JsonResponse({"id": 999999}, status=200)

        middleware = AuditTrailMiddleware(update_branch)
        request = self.factory.patch(
            f"/api/setup/branches/{self.branch.pk}/",
            data=json.dumps({"company": self.company.pk}),
            content_type="application/json",
        )
        request.user = self.user
        middleware(request)
        event = AuditEvent.objects.get()
        self.assertEqual(event.metadata["before"]["code"], "01")
        self.assertEqual(event.metadata["after"]["code"], "02")
        self.assertEqual(event.metadata["document_type"], "companies.branch")
        self.assertEqual(event.object_id, str(self.branch.pk))
        self.assertEqual(event.actor_username_snapshot, "audit-user")

    def test_document_create_records_resolved_type_and_created_object_id(self):
        created = {}

        def create_branch(_request):
            created["branch"] = Branch.objects.create(
                company=self.company, code="NEW", name_ar="فرع جديد",
            )
            return JsonResponse({"id": created["branch"].pk}, status=201)

        middleware = AuditTrailMiddleware(create_branch)
        request = self.factory.post(
            "/api/setup/branches/",
            data=json.dumps({"company": self.company.pk}),
            content_type="application/json",
        )
        request.user = self.user
        middleware(request)

        event = AuditEvent.objects.get()
        self.assertEqual(event.object_id, str(created["branch"].pk))
        self.assertEqual(event.company, self.company)
        self.assertEqual(event.action, AuditEvent.Action.CREATE)
        self.assertEqual(event.metadata["document_type"], "companies.branch")
        self.assertEqual(event.metadata["after"]["code"], "NEW")

    def test_document_snapshot_includes_sales_line_price_and_discount_values(self):
        class Rows(list):
            def all(self):
                return self

            def order_by(self, *_args):
                return self

        line = SimpleNamespace(
            product_id=17, delivery_line_id=23, quantity=Decimal("2"),
            unit_price=Decimal("125.00"), discount_percent=Decimal("7.5"),
            discount_amount=Decimal("18.75"), net_amount=Decimal("231.25"),
            tax_rate=Decimal("14"), tax_code_id=4, tax_amount=Decimal("32.375"),
            total_amount=Decimal("263.625"), transaction_unit_price=None,
            discount_rule_id=None,
        )
        invoice = SimpleNamespace(
            _meta=SimpleNamespace(app_label="sales", model_name="salesinvoice", concrete_fields=[]),
            status="draft", lines=Rows([line]),
        )
        snapshot = _safe_model_snapshot(invoice)
        self.assertEqual(snapshot["status"], "draft")
        self.assertEqual(snapshot["line_items"][0]["unit_price"], "125.00")
        self.assertEqual(snapshot["line_items"][0]["discount_percent"], "7.5")
        self.assertEqual(snapshot["line_items"][0]["product_id"], 17)

    def test_failed_write_attempt_is_recorded_as_failed(self):
        middleware = AuditTrailMiddleware(lambda _request: JsonResponse({"detail": "denied"}, status=403))
        request = self.factory.patch(
            "/api/inventory/products/5/",
            data=json.dumps({"company": self.company.pk}),
            content_type="application/json",
        )
        request.user = self.user
        middleware(request)
        event = AuditEvent.objects.get()
        self.assertFalse(event.succeeded)
        self.assertEqual(event.status_code, 403)
        self.assertEqual(event.action, AuditEvent.Action.UPDATE)

    def test_read_requests_are_not_recorded(self):
        middleware = AuditTrailMiddleware(lambda _request: JsonResponse({"ok": True}))
        request = self.factory.get("/api/accounting/journal-entries/")
        request.user = self.user
        middleware(request)
        self.assertEqual(AuditEvent.objects.count(), 0)

    def test_superuser_api_read_is_audited_with_global_visibility_metadata(self):
        root = get_user_model().objects.create_superuser(
            username="audit-global-root", email="audit-root@example.test", password="test-password",
        )
        middleware = AuditTrailMiddleware(lambda _request: JsonResponse({"count": 0}))
        request = self.factory.get("/api/sales-documents/invoices/")
        request.user = root
        middleware(request)
        event = AuditEvent.objects.get(actor=root)
        self.assertEqual(event.action, AuditEvent.Action.ACTION)
        self.assertEqual(event.resource, "sales-documents/invoices")
        self.assertTrue(event.succeeded)
        self.assertTrue(event.metadata["superuser_api_read"])
        self.assertTrue(event.metadata["global_company_branch_visibility_applies"])


    def test_delete_keeps_company_scope_after_target_row_is_removed(self):
        branch = self.branch
        branch_id = branch.pk

        def delete_target(_request):
            branch.delete()
            return HttpResponse(status=204)

        middleware = AuditTrailMiddleware(delete_target)
        request = self.factory.delete(f"/api/setup/branches/{branch_id}/")
        request.user = self.user
        middleware(request)

        event = AuditEvent.objects.get()
        self.assertEqual(event.action, AuditEvent.Action.DELETE)
        self.assertEqual(event.company_id, self.company.pk)
        self.assertIsNone(event.branch_id)
        self.assertEqual(event.object_id, str(branch_id))

    def test_real_api_write_is_audited_before_drf_consumes_body(self):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.post("/api/setup/branches/", {
            "company": self.company.pk, "code": "DENIED", "name_ar": "محاولة مرفوضة",
        }, format="json")
        self.assertEqual(response.status_code, 403)
        event = AuditEvent.objects.get()
        self.assertEqual(event.company_id, self.company.pk)
        self.assertEqual(event.action, AuditEvent.Action.CREATE)
        self.assertFalse(event.succeeded)
        self.assertEqual(event.status_code, 403)
        self.assertNotIn("محاولة مرفوضة", str(event.metadata))

    def test_audit_events_cannot_be_changed_or_deleted(self):
        event = AuditEvent.objects.create(
            actor=self.user, company=self.company, action="create",
            resource="test", http_method="POST", status_code=201, succeeded=True,
        )
        event.resource = "tampered"
        with self.assertRaises(TypeError):
            event.save()
        with self.assertRaises(TypeError):
            event.delete()
        with self.assertRaises(TypeError):
            AuditEvent.objects.filter(pk=event.pk).update(resource="tampered")
        with self.assertRaises(TypeError):
            AuditEvent.objects.filter(pk=event.pk).delete()
        self.assertEqual(AuditEvent.objects.get(pk=event.pk).resource, "test")


    def test_postgresql_trigger_blocks_raw_sql_mutation(self):
        event = AuditEvent.objects.create(
            actor=self.user, company=self.company, action="create",
            resource="immutable-test", http_method="POST", status_code=201, succeeded=True,
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE audit_auditevent SET resource = %s WHERE id = %s",
                        ["tampered", event.pk],
                    )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("DELETE FROM audit_auditevent WHERE id = %s", [event.pk])
        self.assertEqual(AuditEvent.objects.get(pk=event.pk).resource, "immutable-test")


    def test_audit_history_protects_branch_and_actor_identity(self):
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="create", resource="protected-test", http_method="POST",
            status_code=201, succeeded=True,
        )
        with self.assertRaises(ProtectedError):
            self.branch.delete()
        with self.assertRaises(ProtectedError):
            self.user.delete()
        self.assertTrue(Branch.objects.filter(pk=self.branch.pk).exists())
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())


class AuditEventApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="audit-reader", password="test-password")
        self.currency = Currency.objects.create(code="SAR", name_ar="ريال")
        self.company = Company.objects.create(
            code="OWN-AUD", name_ar="شركة مسموحة", country="SA",
            activity="service", base_currency=self.currency,
        )
        self.branch = Branch.objects.create(company=self.company, code="A", name_ar="فرع أ")
        self.other_company = Company.objects.create(
            code="OTHER-AUD", name_ar="شركة أخرى", country="EG",
            activity="commercial", base_currency=self.currency,
        )
        self.other_branch = Branch.objects.create(company=self.other_company, code="B", name_ar="فرع ب")
        CompanyMembership.objects.create(
            user=self.user, company=self.company, role="accountant", all_branches=True
        )
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="create", resource="accounting/journal-entries",
            http_method="POST", status_code=201, succeeded=True,
        )
        AuditEvent.objects.create(
            actor=self.user, company=self.other_company, branch=self.other_branch,
            action="delete", resource="inventory/products",
            http_method="DELETE", status_code=204, succeeded=True,
        )
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="update", resource="hr/employees/7",
            http_method="PATCH", status_code=200, succeeded=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_audit_list_is_scoped_to_authorized_companies_and_branches(self):
        response = self.client.get("/api/audit/events/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["company_id"], self.company.pk)

    def test_audit_events_can_be_filtered_by_actor_and_document(self):
        event = AuditEvent.objects.create(
            actor=self.user, actor_username_snapshot="audit-reader",
            actor_name_snapshot="Audit Reader", company=self.company, branch=self.branch,
            action="update", resource="purchasing/purchase-orders/12",
            object_id="12", http_method="PATCH", status_code=200, succeeded=True,
        )
        response = self.client.get(
            "/api/audit/events/?company=%s&object_id=12&actor=audit-reader" % self.company.pk
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["actor_username"], "audit-reader")
        self.assertEqual(response.data["results"][0]["id"], event.pk)

    def test_operational_roles_are_limited_to_their_modules(self):
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = "purchasing_manager"
        membership.save()
        accounting_response = self.client.get("/api/accounting/journal-entries/?company=%s" % self.company.pk)
        purchasing_response = self.client.get("/api/purchasing/orders/?company=%s" % self.company.pk)
        self.assertEqual(accounting_response.status_code, 403)
        self.assertEqual(purchasing_response.status_code, 200)

    def test_viewer_role_cannot_read_company_audit_log(self):
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = "viewer"
        membership.save()
        response = self.client.get("/api/audit/events/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 0)

    def test_accountant_cannot_read_hr_audit_events(self):
        response = self.client.get("/api/audit/events/?company=%s" % self.company.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertFalse(any(item["resource"].startswith("hr/") for item in response.data["results"]))

    def test_hr_manager_and_hr_auditor_can_read_only_hr_audit_events(self):
        for role in ("hr_manager", "hr_auditor"):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(
                    username="audit-%s" % role, password="test-password"
                )
                CompanyMembership.objects.create(
                    user=user, company=self.company, role=role, all_branches=True
                )
                client = APIClient()
                client.force_authenticate(user)
                response = client.get("/api/audit/events/?company=%s" % self.company.pk)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data["count"], 1)
                self.assertEqual(response.data["results"][0]["resource"], "hr/employees/7")

    def test_internal_auditor_can_read_company_audit_except_hr(self):
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = "internal_auditor"
        membership.save()
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="update", resource="inventory/products/9",
            http_method="PATCH", status_code=200, succeeded=True,
        )
        response = self.client.get("/api/audit/events/?company=%s" % self.company.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        self.assertFalse(any(item["resource"].startswith("hr/") for item in response.data["results"]))

    def test_internal_auditor_is_read_only_for_company_apis(self):
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = "internal_auditor"
        membership.save()
        response = self.client.post("/api/accounting/journal-entries/", {
            "company": self.company.pk,
        }, format="json")
        self.assertEqual(response.status_code, 403, response.data)

    def test_company_admin_can_read_all_company_audit_modules(self):
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.role = "admin"
        membership.save()
        response = self.client.get("/api/audit/events/?company=%s" % self.company.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)

    def test_audit_limit_is_bounded(self):
        response = self.client.get("/api/audit/events/?limit=9999")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

    def test_audit_events_support_offset_pagination_with_total_count(self):
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="update", resource="accounting/accounts/1",
            http_method="PATCH", status_code=200, succeeded=True,
        )
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="action", resource="accounting/journal-entries/2/post",
            http_method="POST", status_code=200, succeeded=True,
        )
        first = self.client.get("/api/audit/events/?limit=2&offset=0")
        second = self.client.get("/api/audit/events/?limit=2&offset=2")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["count"], 3)
        self.assertEqual(second.data["count"], 3)
        self.assertEqual(len(first.data["results"]), 2)
        self.assertEqual(len(second.data["results"]), 1)
        self.assertNotEqual(first.data["results"][0]["id"], second.data["results"][0]["id"])

    def test_audit_offset_must_be_non_negative_integer(self):
        response = self.client.get("/api/audit/events/?offset=-1")
        self.assertEqual(response.status_code, 400)

    def test_audit_list_omits_network_identifiers(self):
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="update", resource="accounting/accounts/2",
            http_method="PATCH", status_code=200, succeeded=True,
            ip_address="192.0.2.11", user_agent="private browser fingerprint",
        )
        response = self.client.get("/api/audit/events/?company=%s" % self.company.pk)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("ip_address", response.data["results"][0])
        self.assertNotIn("user_agent", response.data["results"][0])


    def test_document_history_returns_only_exact_document_type_and_company(self):
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="create", resource="sales-documents/invoices",
            object_id="41", http_method="POST", status_code=201, succeeded=True,
            metadata={"document_type": "sales.salesinvoice", "after": {"invoice_number": "INV-41"}},
        )
        AuditEvent.objects.create(
            actor=self.user, company=self.company, branch=self.branch,
            action="update", resource="treasury/transactions",
            object_id="41", http_method="PATCH", status_code=200, succeeded=True,
            metadata={"document_type": "treasury.treasurytransaction"},
        )
        AuditEvent.objects.create(
            actor=self.user, company=self.other_company, branch=self.other_branch,
            action="update", resource="sales-documents/invoices",
            object_id="41", http_method="PATCH", status_code=200, succeeded=True,
            metadata={"document_type": "sales.salesinvoice"},
        )
        response = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "41", "document_type": "sales.salesinvoice"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["metadata"]["after"]["invoice_number"], "INV-41")

    def test_document_history_requires_auditor_membership(self):
        response = self.client.get(
            "/api/audit/document-history/",
            {"company": self.other_company.pk, "object_id": "41", "document_type": "sales.salesinvoice"},
        )
        self.assertEqual(response.status_code, 403)


    def test_operational_member_can_read_history_for_documents_in_their_company(self):
        operator = get_user_model().objects.create_user(
            username="audit-purchasing-operator", password="test-password",
        )
        CompanyMembership.objects.create(
            user=operator, company=self.company,
            role=CompanyMembership.Role.PURCHASING_OFFICER, all_branches=True,
        )
        AuditEvent.objects.create(
            actor=operator, company=self.company, branch=self.branch,
            action="create", resource="purchasing/orders", object_id="52",
            http_method="POST", status_code=201, succeeded=True,
            metadata={"document_type": "purchasing.purchaseorder"},
        )
        self.client.force_authenticate(operator)
        response = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "52", "document_type": "purchasing.purchaseorder"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

    def test_hr_document_history_is_not_visible_to_non_hr_members(self):
        response = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "7", "document_type": "hr.employee"},
        )
        self.assertEqual(response.status_code, 403)


    def test_document_history_respects_explicit_branch_membership(self):
        second_branch = Branch.objects.create(
            company=self.company, code="A2", name_ar="فرع خارج النطاق",
        )
        membership = CompanyMembership.objects.get(user=self.user, company=self.company)
        membership.all_branches = False
        membership.save()
        membership.branches.add(self.branch)
        for object_id, branch in (("61", self.branch), ("62", second_branch)):
            AuditEvent.objects.create(
                actor=self.user, company=self.company, branch=branch,
                action="create", resource="sales/invoices", object_id=object_id,
                http_method="POST", status_code=201, succeeded=True,
                metadata={"document_type": "sales.salesinvoice"},
            )
        allowed = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "61", "document_type": "sales.salesinvoice"},
        )
        denied = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "62", "document_type": "sales.salesinvoice"},
        )
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.data["count"], 1)
        self.assertEqual(denied.status_code, 200)
        self.assertEqual(denied.data["count"], 0)


    def test_sales_role_cannot_read_purchasing_document_history(self):
        operator = get_user_model().objects.create_user(
            username="audit-sales-operator", password="test-password",
        )
        CompanyMembership.objects.create(
            user=operator, company=self.company,
            role=CompanyMembership.Role.SALES_OFFICER, all_branches=True,
        )
        AuditEvent.objects.create(
            actor=operator, company=self.company, branch=self.branch,
            action="create", resource="purchasing/orders", object_id="53",
            http_method="POST", status_code=201, succeeded=True,
            metadata={"document_type": "purchasing.purchaseorder"},
        )
        self.client.force_authenticate(operator)
        response = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "53", "document_type": "purchasing.purchaseorder"},
        )
        self.assertEqual(response.status_code, 403)

    def test_authorized_hr_officer_can_read_hr_document_history(self):
        operator = get_user_model().objects.create_user(
            username="audit-hr-operator", password="test-password",
        )
        CompanyMembership.objects.create(
            user=operator, company=self.company,
            role=CompanyMembership.Role.HR_OFFICER, all_branches=True,
        )
        AuditEvent.objects.create(
            actor=operator, company=self.company, branch=self.branch,
            action="create", resource="hr/recruitment/requests", object_id="54",
            http_method="POST", status_code=201, succeeded=True,
            metadata={"document_type": "hr.recruitmentrequest"},
        )
        self.client.force_authenticate(operator)
        response = self.client.get(
            "/api/audit/document-history/",
            {"company": self.company.pk, "object_id": "54", "document_type": "hr.recruitmentrequest"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)


    def test_document_history_paginates_and_omits_network_identifiers(self):
        for index in range(3):
            AuditEvent.objects.create(
                actor=self.user, company=self.company, branch=self.branch,
                action="update", resource="sales/invoices", object_id="88",
                http_method="PATCH", status_code=200, succeeded=True,
                ip_address="192.0.2.10", user_agent="private browser fingerprint",
                metadata={"document_type": "sales.salesinvoice"},
            )
        response = self.client.get(
            "/api/audit/document-history/",
            {
                "company": self.company.pk, "object_id": "88",
                "document_type": "sales.salesinvoice", "limit": "2", "offset": "1",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 3)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertNotIn("ip_address", response.data["results"][0])
        self.assertNotIn("user_agent", response.data["results"][0])

    def test_document_history_denies_unmapped_document_types_by_default(self):
        response = self.client.get(
            "/api/audit/document-history/",
            {
                "company": self.company.pk, "object_id": "90",
                "document_type": "unknownapp.somemodel",
            },
        )
        self.assertEqual(response.status_code, 403)


class AuthenticationAndAdminAuditSignalTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="signal-audit-user", password="test-password"
        )
        self.factory = RequestFactory()

    def test_successful_login_is_audited(self):
        request = self.factory.post("/login/")
        user_logged_in.send(
            sender=get_user_model(), request=request, user=self.user
        )
        event = AuditEvent.objects.get(resource="authentication.login")
        self.assertEqual(event.actor, self.user)
        self.assertTrue(event.succeeded)
        self.assertEqual(event.status_code, 200)
        self.assertEqual(event.http_method, "AUTH")
        self.assertEqual(event.metadata, {"event": "login"})

    def test_logout_is_audited(self):
        request = self.factory.post("/logout/")
        user_logged_out.send(
            sender=get_user_model(), request=request, user=self.user
        )
        event = AuditEvent.objects.get(resource="authentication.logout")
        self.assertEqual(event.actor, self.user)
        self.assertTrue(event.succeeded)
        self.assertEqual(event.status_code, 200)

    def test_failed_login_is_audited_without_credentials(self):
        request = self.factory.post("/login/")
        user_login_failed.send(
            sender=get_user_model(),
            credentials={"username": "private-user", "password": "private-password"},
            request=request,
        )
        event = AuditEvent.objects.get(resource="authentication.login_failed")
        self.assertIsNone(event.actor)
        self.assertFalse(event.succeeded)
        self.assertEqual(event.status_code, 401)
        self.assertEqual(event.object_id, "")
        self.assertEqual(event.metadata, {"event": "login_failed"})
        self.assertNotIn("private-user", str(event.metadata))
        self.assertNotIn("private-password", str(event.metadata))

    def test_django_admin_audit_is_scoped_to_company_and_branch(self):
        currency = Currency.objects.create(code="EGP", name_ar="جنيه")
        company = Company.objects.create(
            code="ADMIN-SCOPE", name_ar="شركة الإدارة", country="EG",
            activity="commercial", base_currency=currency,
        )
        branch = Branch.objects.create(
            company=company, code="ADM", name_ar="فرع الإدارة"
        )
        content_type = ContentType.objects.get_for_model(Branch)
        LogEntry.objects.create(
            user=self.user,
            content_type=content_type,
            object_id=str(branch.pk),
            object_repr="فرع الإدارة",
            action_flag=CHANGE,
            change_message="changed",
        )
        event = AuditEvent.objects.get(
            resource="django_admin.companies.branch",
            object_id=str(branch.pk),
        )
        self.assertEqual(event.company, company)
        self.assertEqual(event.branch, branch)

    def test_django_admin_add_change_and_delete_are_audited(self):
        content_type = ContentType.objects.get_for_model(get_user_model())
        for flag, expected in (
            (ADDITION, AuditEvent.Action.CREATE),
            (CHANGE, AuditEvent.Action.UPDATE),
            (DELETION, AuditEvent.Action.DELETE),
        ):
            with self.subTest(flag=flag):
                LogEntry.objects.create(
                    user=self.user,
                    content_type=content_type,
                    object_id=str(self.user.pk),
                    object_repr="Signal audit user",
                    action_flag=flag,
                    change_message="changed",
                )
                event = AuditEvent.objects.get(
                    resource="django_admin.accounts.user",
                    action=expected,
                )
                self.assertEqual(event.actor, self.user)
                self.assertEqual(event.object_id, str(self.user.pk))
                self.assertEqual(event.http_method, "ADMIN")
                self.assertTrue(event.succeeded)
                self.assertEqual(event.metadata["event"], "admin_change")



class SessionCookieSecuritySettingsTests(TestCase):
    def test_sessions_have_eight_hour_limit_and_expire_when_browser_closes(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 8 * 60 * 60)
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)
