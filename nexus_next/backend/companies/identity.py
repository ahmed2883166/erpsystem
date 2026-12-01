"""Company-aware employee identity fields for document attribution."""

from django.db import DatabaseError
from rest_framework import serializers


class EmployeeActorNameField(serializers.Field):
    """Render a linked employee's Arabic name, with safe account-name fallbacks."""

    def to_representation(self, user):
        if user is None:
            return None
        instance = getattr(self.parent, "instance", None)
        company_id = getattr(instance, "company_id", None)
        if company_id is None:
            for relation in (
                "employee", "cycle", "payroll_cycle", "order", "invoice",
                "stock_movement", "request", "result", "receipt",
            ):
                related = getattr(instance, relation, None) if instance is not None else None
                company_id = getattr(related, "company_id", None) if related is not None else None
                if company_id is not None:
                    break
        try:
            from hr.models import Employee

            employees = Employee.objects.filter(user_id=user.pk)
            if company_id is not None:
                employees = employees.filter(company_id=company_id)
            else:
                employees = employees.order_by("company_id", "pk")
                if employees.values("company_id").distinct().count() > 1:
                    employees = Employee.objects.none()
            employee_name = employees.values_list("full_name_ar", flat=True).first()
            if employee_name:
                return employee_name
        except (ImportError, DatabaseError):
            # Identity display must not make a document unreadable if HR is unavailable.
            pass
        return getattr(user, "display_name", "") or user.get_full_name() or user.get_username()
