from io import StringIO

from django.core.management import call_command, CommandError
from django.test import TestCase

from accounting.models import ChartOfAccount
from companies.models import Branch, Company
from customers.models import Customer
from hr.models import Employee, PayrollResult
from inventory.models import Product
from purchasing.models import PurchaseOrder
from sales.models import SalesOrder
from suppliers.models import Supplier
from treasury.models import TreasuryTransaction


class RealisticTestDataSeedTests(TestCase):
    def test_seed_builds_realistic_module_data_and_is_idempotent(self):
        output = StringIO()
        call_command(
            "seed_realistic_test_data",
            confirm=True,
            company_code="SEED-TEST",
            stdout=output,
        )
        company = Company.objects.get(code="SEED-TEST")

        expected_counts = {
            "branches": (Branch, 5),
            "accounts": (ChartOfAccount, 150),
            "products": (Product, 50),
            "customers": (Customer, 100),
            "suppliers": (Supplier, 100),
            "employees": (Employee, 100),
            "sales_orders": (SalesOrder, 100),
            "purchase_orders": (PurchaseOrder, 100),
            "treasury_transactions": (TreasuryTransaction, 100),
        }
        for label, (model, expected) in expected_counts.items():
            queryset = model.objects.filter(company=company)
            if label == "accounts":
                queryset = queryset.filter(code__startswith="TST-")
            elif label == "branches":
                queryset = queryset.filter(code__startswith="TST-BR-")
            elif label == "products":
                queryset = queryset.filter(code__startswith="TST-PRD-")
            elif label == "customers":
                queryset = queryset.filter(code__startswith="TST-CUS-")
            elif label == "suppliers":
                queryset = queryset.filter(code__startswith="TST-SUP-")
            elif label == "employees":
                queryset = queryset.filter(code__startswith="TST-EMP-")
            elif label == "sales_orders":
                queryset = queryset.filter(order_number__startswith="TST-SO-")
            elif label == "purchase_orders":
                queryset = queryset.filter(order_number__startswith="TST-PO-")
            elif label == "treasury_transactions":
                queryset = queryset.filter(document_number__startswith="TST-TR-")
            self.assertEqual(queryset.count(), expected, label)

        self.assertEqual(PayrollResult.objects.filter(cycle__company=company).count(), 100)
        self.assertEqual(
            SalesOrder.objects.filter(company=company).exclude(status=SalesOrder.Status.DRAFT).count(),
            0,
        )
        self.assertEqual(
            PurchaseOrder.objects.filter(company=company).exclude(status=PurchaseOrder.Status.DRAFT).count(),
            0,
        )
        self.assertEqual(
            TreasuryTransaction.objects.filter(company=company).exclude(
                status=TreasuryTransaction.Status.DRAFT
            ).count(),
            0,
        )

        call_command(
            "seed_realistic_test_data",
            confirm=True,
            company_code="SEED-TEST",
            stdout=StringIO(),
        )
        self.assertEqual(ChartOfAccount.objects.filter(company=company, code__startswith="TST-").count(), 150)
        self.assertEqual(SalesOrder.objects.filter(company=company, order_number__startswith="TST-SO-").count(), 100)
        self.assertEqual(PurchaseOrder.objects.filter(company=company, order_number__startswith="TST-PO-").count(), 100)

    def test_seed_requires_explicit_confirmation(self):
        with self.assertRaises(CommandError):
            call_command("seed_realistic_test_data", company_code="NO-CONFIRM")
        self.assertFalse(Company.objects.filter(code="NO-CONFIRM").exists())
