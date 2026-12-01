"""وسيط تسجيل الطلبات والأحداث الأمنية المهمة دون تخزين بيانات اعتماد حساسة."""

import ipaddress
import json
import logging
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.urls import Resolver404, resolve

from companies.access import is_platform_owner
from companies.models import Branch, Company
from .models import AuditEvent

logger = logging.getLogger(__name__)


def _actor_display_name(actor, company_id=None):
    """Prefer the employee's company-specific Arabic name for audit attribution."""
    if not actor:
        return "مستخدم غير مسجل"
    try:
        from hr.models import Employee
        employees = Employee.objects.filter(user_id=actor.pk)
        if company_id is not None:
            employees = employees.filter(company_id=company_id)
        employee_name = employees.order_by("company_id", "pk").values_list("full_name_ar", flat=True).first()
        if employee_name:
            return employee_name
    except Exception:
        logger.exception("Could not resolve employee display name for audit event")
    return getattr(actor, "display_name", "") or actor.get_full_name() or actor.get_username()


_HR_AUDIT_SNAPSHOT_FIELDS = {
    "status", "kind", "work_date", "start_date", "end_date", "effective_from", "effective_to",
    "hire_date", "termination_date", "days", "department_id", "branch_id",
    "worked_hours", "overtime_hours", "late_minutes", "friday_worked",
    "period_start", "period_end", "payment_date", "approved_by_id",
    "entered_by_id", "created_by_id", "updated_by_id", "reviewed_by_id",
    "calculated_by_id", "posted_by_id", "payment_prepared_by_id", "paid_by_id",
    "approved_at", "reviewed_at", "calculated_at", "posted_at",
    "payment_prepared_at", "paid_at", "accepted_by_id", "interviewer_id",
    "decided_by_id", "settled_by_id", "disbursed_by_id", "changed_by_id",
    "custody_cleared_by_id", "requested_by_id", "action", "event_type",
    "stage", "effective_date", "decided_at", "disbursed_at", "custody_cleared_at",
    "created_at", "updated_at",
}
_AUDIT_SNAPSHOT_FIELDS = {
    "status", "approval_status", "code", "order_number", "invoice_number", "receipt_number",
    "quotation_number", "movement_number", "transfer_number", "entry_number",
    "entry_date", "invoice_date", "order_date", "receipt_date", "quotation_date",
    "unit_price", "price", "discount_percent", "discount_total", "net_total",
    "tax_total", "grand_total", "quantity", "received_quantity", "approved_by_id",
    "reviewed_by_id", "created_by_id", "posted_by_id", "received_by_id",
    "dispatched_by_id", "confirmed_by_id", "awarded_by_id", "rejected_by_id",
    "requested_by_id", "submitted_by_id", "sent_by_id", "accepted_by_id", "paid_by_id", "decided_by_id", "supplier_id",
    "customer_id", "warehouse_id", "branch_id", "reason", "discount_reason", "price_override_reason", "decision_note", "source_type",
    "invoice_number", "order_number", "request_number", "receipt_number", "delivery_number",
    "quotation_number", "entry_number", "document_number",
    "submitted_at", "sent_at", "accepted_at", "approved_at", "reviewed_at", "posted_at",
    "received_at", "delivered_at", "confirmed_at", "awarded_at", "paid_at", "reversed_at",
}


def _safe_model_snapshot(instance):
    """Capture operational document fields only; never persist HR or credential data."""
    if instance is None:
        return {}
    allowed_fields = (
        _HR_AUDIT_SNAPSHOT_FIELDS
        if instance._meta.app_label == "hr"
        else _AUDIT_SNAPSHOT_FIELDS
    )
    values = {}
    concrete_names = {field.attname for field in instance._meta.concrete_fields}
    for name in allowed_fields:
        if name not in concrete_names and not hasattr(instance, name):
            continue
        try:
            value = getattr(instance, name, None)
        except (AttributeError, ObjectDoesNotExist):
            continue
        if value is None or isinstance(value, (str, int, float, bool)):
            values[name] = value
        elif hasattr(value, "isoformat"):
            values[name] = value.isoformat()
        else:
            values[name] = str(value)
    line_config = _AUDIT_LINE_FIELDS.get(instance._meta.model_name)
    if line_config:
        relation_path, fields = line_config
        related = instance
        for part in relation_path.split("."):
            related = getattr(related, part, None)
            if related is None:
                break
        if related is not None:
            rows = []
            for line in related.all().order_by("pk")[:201]:
                row = {}
                for field in fields:
                    try:
                        value = getattr(line, field, None)
                    except (AttributeError, ObjectDoesNotExist):
                        continue
                    if value is None or isinstance(value, (str, int, float, bool)):
                        row[field] = value
                    elif hasattr(value, "isoformat"):
                        row[field] = value.isoformat()
                    else:
                        row[field] = str(value)
                rows.append(row)
            values["line_items"] = rows[:200]
            if len(rows) > 200:
                values["line_items_truncated"] = True
                values["line_items_captured"] = 200
    return values
_ACTIONS = {
    "POST": AuditEvent.Action.CREATE,
    "PUT": AuditEvent.Action.UPDATE,
    "PATCH": AuditEvent.Action.UPDATE,
    "DELETE": AuditEvent.Action.DELETE,
}
_ACTION_ENDPOINTS = {
    "post", "reverse", "dispose", "depreciate", "approve", "reject", "transfer",
    "confirm", "cancel", "reconcile", "reopen", "submit", "review", "award",
    "send", "accept", "decline", "advance", "hire", "settle", "complete",
    "pay", "mark-paid", "close", "open", "receive", "deliver", "dispatch",
    "send_to_review", "prepare_payment", "complete_payment",
    "cancel_payment_preparation", "my-payslips",
}

_AUDIT_LINE_FIELDS = {
    "purchaseorder": ("lines", ("product_id", "quantity", "unit_price", "tax_rate", "received_quantity")),
    "purchaserequisition": ("lines", ("product_id", "requested_quantity", "estimated_unit_price")),
    "purchaseinvoice": ("lines", ("receipt_line_id", "description", "expense_account_id", "cost_center_id", "billed_quantity", "unit_price", "transaction_unit_price", "tax_rate", "tax_code_id", "net_amount", "tax_amount", "total_amount")),
    "salesorder": ("lines", ("product_id", "quantity", "unit_price", "tax_rate", "tax_code_id", "discount_percent", "discount_reason", "discount_amount", "net_amount", "tax_amount", "total_amount")),
    "salesquotation": ("lines", ("product_id", "quantity", "unit_price", "tax_rate", "tax_code_id", "discount_percent", "discount_reason", "discount_rule_id", "discount_amount", "net_amount", "tax_amount", "total_amount")),
    "salesinvoice": ("lines", ("product_id", "delivery_line_id", "quantity", "unit_price", "transaction_unit_price", "tax_rate", "tax_code_id", "discount_percent", "discount_reason", "discount_rule_id", "discount_amount", "net_amount", "tax_amount", "total_amount")),
    "purchasereceipt": ("stock_movement.lines", ("product_id", "quantity", "unit_cost", "cost_amount", "expiry_date", "destination_location_id")),
    "salesdelivery": ("stock_movement.lines", ("product_id", "quantity", "expiry_date", "source_location_id")),
}


def _numeric_id(value):
    """تطبيع قيمة المعرّف الرقمي قبل تسجيل مرجع التدقيق."""
    if isinstance(value, dict):
        value = value.get("id") or value.get("pk")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return None


def _json_object(raw):
    """قراءة نص JSON وإرجاع كائن آمن عند صلاحية المحتوى."""
    if not raw or len(raw) > 65536:
        return {}
    try:
        value = json.loads(raw.decode("utf-8"))
        return value if isinstance(value, dict) else {}
    except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        return {}


def _target_before_request(request):
    """Capture ownership before a DELETE removes the target row."""
    try:
        match = resolve(request.path_info)
    except Resolver404:
        return None, None, None, None, None
    view_class = getattr(match.func, "cls", None)
    queryset = getattr(view_class, "queryset", None)
    serializer_class = getattr(view_class, "serializer_class", None)
    model = getattr(queryset, "model", None) or getattr(
        getattr(serializer_class, "Meta", None), "model", None
    )
    object_id = _numeric_id(match.kwargs.get("pk") or match.kwargs.get("id"))
    if model is None:
        return object_id, None, None, None, None
    # Collection POST routes have no URL object ID. Keep the resolved model so
    # the response ID can be tied to its concrete document type after creation.
    if object_id is None:
        return None, None, None, None, model
    instance = model._default_manager.filter(pk=object_id).first()
    if instance is None:
        return object_id, None, None, None, model
    if isinstance(instance, Company):
        return object_id, instance.pk, None, _safe_model_snapshot(instance), model
    company_id = getattr(instance, "company_id", None)
    branch_id = getattr(instance, "branch_id", None)
    if company_id is None:
        for relation_path in (
            "order", "invoice", "purchase_order", "sales_order", "sales_invoice",
            "movement", "transfer", "employee", "cycle", "receipt", "rfq",
            "quotation", "count", "warehouse", "policy", "request",
            "candidate__request", "result__cycle", "candidate__request__company",
        ):
            related = instance
            for relation_name in relation_path.split("__"):
                related = getattr(related, relation_name, None) if related is not None else None
            if related is None:
                continue
            company_id = getattr(related, "company_id", None)
            branch_id = branch_id or getattr(related, "branch_id", None)
            if company_id is None:
                related_employee = getattr(related, "employee", None)
                company_id = getattr(related_employee, "company_id", None)
            related_warehouse = getattr(related, "warehouse", None)
            if branch_id is None and related_warehouse is not None:
                branch_id = getattr(related_warehouse, "branch_id", None)
            if company_id is not None:
                break
    if company_id is None and branch_id:
        branch = Branch.objects.filter(pk=branch_id).only("company_id").first()
        company_id = branch.company_id if branch else None
    return object_id, company_id, branch_id, _safe_model_snapshot(instance), model


class AuditTrailMiddleware:
    """Record API write attempts without persisting request/response payloads."""

    def __init__(self, get_response):
        """تهيئة وسيط سجل التدقيق وربطه بمعالج الطلب التالي."""
        self.get_response = get_response

    def __call__(self, request):
        """تسجيل أثر الطلب والتغيرات الناتجة عنه وفق قواعد التدقيق."""
        method = request.method.upper()
        is_global_superuser_read = (
            method == "GET"
            and request.path.startswith(("/api/", "/admin/"))
            and getattr(getattr(request, "user", None), "is_authenticated", False)
            and getattr(request.user, "is_superuser", False)
            and not is_platform_owner(request.user)
        )
        should_audit = (request.path.startswith("/api/") and method in _ACTIONS) or is_global_superuser_read
        try:
            prior_object_id, prior_company_id, prior_branch_id, prior_snapshot, target_model = (
                _target_before_request(request) if should_audit else (None, None, None, None, None)
            )
        except Exception:
            # Audit context lookup must never prevent the business request from running.
            logger.exception("Could not resolve the target before request")
            prior_object_id, prior_company_id, prior_branch_id, prior_snapshot, target_model = None, None, None, None, None
        raw_body = b""
        if should_audit and "json" in request.META.get("CONTENT_TYPE", "").lower():
            try:
                content_length = int(request.META.get("CONTENT_LENGTH") or 0)
                if content_length <= 65536:
                    # Cache the body before DRF consumes the request stream.
                    raw_body = request.body
            except (ValueError, OSError):
                raw_body = b""
        response = self.get_response(request)
        if not should_audit:
            return response

        try:
            payload = {}
            if raw_body:
                payload = _json_object(raw_body)

            requested_company_id = _numeric_id(
                request.GET.get("company") or payload.get("company") or payload.get("company_id")
            )
            requested_branch_id = _numeric_id(
                request.GET.get("branch") or payload.get("branch") or payload.get("branch_id")
            )
            # Existing target ownership is authoritative; request-controlled values
            # may describe a different tenant and must never override it.
            if prior_object_id is not None:
                company_id = prior_company_id
                branch_id = prior_branch_id
            else:
                company_id = requested_company_id
                branch_id = requested_branch_id
            company = Company.objects.filter(pk=company_id).first() if company_id else None
            branch = Branch.objects.select_related("company").filter(pk=branch_id).first() if branch_id else None
            if branch and company and branch.company_id != company.pk:
                branch = None
            if branch and company is None:
                company = branch.company

            response_data = {}
            content_type = response.get("Content-Type", "")
            if "json" in content_type.lower() and not getattr(response, "streaming", False):
                response_data = _json_object(response.content)
            # A detail/action request belongs to the existing target even when its
            # response contains the ID of a newly created related journal or record.
            object_id = prior_object_id if prior_object_id is not None else _numeric_id(response_data.get("id"))
            path_parts = [part for part in request.path.rstrip("/").split("/") if part]
            if object_id is None and path_parts:
                object_id = _numeric_id(path_parts[-1])
            after_snapshot = {}
            if target_model is not None and object_id is not None and response.status_code < 400:
                current = target_model._default_manager.filter(pk=object_id).first()
                after_snapshot = _safe_model_snapshot(current)

            action = _ACTIONS.get(method, AuditEvent.Action.ACTION)
            if method == "POST" and path_parts and path_parts[-1].lower() in _ACTION_ENDPOINTS:
                action = AuditEvent.Action.ACTION

            user = getattr(request, "user", None)
            actor = user if getattr(user, "is_authenticated", False) else None
            request_id = request.META.get("HTTP_X_REQUEST_ID", "")
            try:
                request_id = uuid.UUID(request_id) if request_id else uuid.uuid4()
            except (ValueError, TypeError, AttributeError):
                request_id = uuid.uuid4()

            ip_address = request.META.get("REMOTE_ADDR")
            try:
                ip_address = str(ipaddress.ip_address(ip_address)) if ip_address else None
            except ValueError:
                ip_address = None

            resource = request.path.removeprefix("/api/").strip("/")[:180] or "api"
            AuditEvent.objects.create(
                request_id=request_id,
                actor=actor,
                actor_username_snapshot=actor.get_username() if actor else "",
                actor_name_snapshot=_actor_display_name(actor, company.pk if company else None) if actor else "مستخدم غير مسجل",
                company=company,
                branch=branch,
                action=action,
                resource=resource,
                object_id=str(object_id or ""),
                http_method=method,
                status_code=response.status_code,
                succeeded=response.status_code < 400,
                ip_address=ip_address,
                user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
                metadata={
                    "status_code": response.status_code,
                    **({"superuser_api_read": True, "global_company_branch_visibility_applies": True}
                       if is_global_superuser_read else {}),
                    **({"before": prior_snapshot} if prior_snapshot else {}),
                    **({"after": after_snapshot} if after_snapshot else {}),
                    **({"document_type": target_model._meta.label_lower} if target_model is not None else {}),
                },
            )
        except Exception:
            # Auditing must never turn a completed business request into a 500.
            logger.exception("Could not persist NEXUS audit event")
        return response
