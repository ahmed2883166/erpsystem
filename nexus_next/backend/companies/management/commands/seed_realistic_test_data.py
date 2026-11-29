"""Seed an isolated, repeatable AdmRail load-test company without deleting data."""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounting.models import ChartOfAccount
from companies.models import Branch, Company, Currency, FiscalYear
from customers.models import Customer
from hr.models import (
    Department, Employee, JobPosition, PayrollComponent, PayrollCycle,
    PayrollResult, PayrollResultLine,
)
from inventory.models import Product, ProductCategory, UnitOfMeasure, Warehouse
from purchasing.models import PurchaseOrder, PurchaseOrderLine
from sales.models import SalesOrder, SalesOrderLine
from suppliers.models import Supplier
from treasury.models import TreasuryAccount, TreasuryTransaction


class Command(BaseCommand):
    help = (
        "Create deterministic demo/load-test records in a dedicated company. "
        "Existing records are preserved; nothing is deleted."
    )

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true")
        parser.add_argument("--company-code", default="ADMRAIL-LOADTEST")

    @transaction.atomic
    def handle(self, *args, **options):
        if not options["confirm"]:
            raise CommandError("Pass --confirm to create the isolated load-test company.")
        company_code = options["company_code"].strip().upper()
        if not company_code or len(company_code) > 30:
            raise CommandError("--company-code must contain 1-30 characters.")

        currency, _ = Currency.objects.get_or_create(
            code="EGP",
            defaults={
                "name_ar": "جنيه مصري", "name_en": "Egyptian Pound",
                "symbol": "ج.م", "decimal_places": 2,
            },
        )
        company, created = Company.objects.get_or_create(
            code=company_code,
            defaults={
                "name_ar": "شركة اختبار AdmRail",
                "name_en": "AdmRail Load Test Company",
                "country": Company.Country.EGYPT,
                "activity": Company.Activity.COMMERCIAL,
                "base_currency": currency,
            },
        )
        if (
            company.country != Company.Country.EGYPT
            or company.activity != Company.Activity.COMMERCIAL
            or company.base_currency_id != currency.pk
        ):
            raise CommandError(
                f"Company {company_code} already exists with different settings; it was not changed."
            )

        existing_branches = list(Branch.objects.filter(company=company).order_by("code"))
        if any(not branch.code.startswith("TST-BR-") for branch in existing_branches):
            raise CommandError(
                "The selected company contains non-seed branches; refusing to mix test and business data."
            )
        if len(existing_branches) > 5:
            raise CommandError("The selected company already has more than five branches; no data changed.")

        branches = []
        for index in range(1, 6):
            branch, _ = Branch.objects.get_or_create(
                company=company,
                code=f"TST-BR-{index:02d}",
                defaults={
                    "name_ar": f"فرع الاختبار {index}",
                    "address": f"عنوان تجريبي - الفرع {index}",
                    "is_head_office": index == 1,
                },
            )
            branches.append(branch)

        fiscal_year, _ = FiscalYear.objects.get_or_create(
            company=company,
            name="2026",
            defaults={"start_date": "2026-01-01", "end_date": "2026-12-31"},
        )
        start_date = fiscal_year.start_date.isoformat() if hasattr(fiscal_year.start_date, "isoformat") else str(fiscal_year.start_date)
        end_date = fiscal_year.end_date.isoformat() if hasattr(fiscal_year.end_date, "isoformat") else str(fiscal_year.end_date)
        if start_date != "2026-01-01" or end_date != "2026-12-31":
            raise CommandError("The existing 2026 fiscal year has different dates; it was not changed.")

        # 5 nature roots + 10 subgroups + 135 posting accounts = exactly 150.
        nature_specs = (
            ("A", ChartOfAccount.Nature.ASSET, "الأصول"),
            ("L", ChartOfAccount.Nature.LIABILITY, "الالتزامات"),
            ("E", ChartOfAccount.Nature.EQUITY, "حقوق الملكية"),
            ("R", ChartOfAccount.Nature.REVENUE, "الإيرادات"),
            ("X", ChartOfAccount.Nature.EXPENSE, "المصروفات"),
        )
        posting_accounts = []
        for prefix, nature, label in nature_specs:
            root, _ = ChartOfAccount.objects.get_or_create(
                company=company, code=f"TST-{prefix}-ROOT",
                defaults={
                    "name_ar": f"مجموعة {label}", "nature": nature,
                    "is_group": True, "allow_posting": False,
                },
            )
            for group_index in (1, 2):
                group, _ = ChartOfAccount.objects.get_or_create(
                    company=company, code=f"TST-{prefix}-G{group_index}",
                    defaults={
                        "name_ar": f"{label} - مجموعة {group_index}",
                        "nature": nature, "parent": root,
                        "is_group": True, "allow_posting": False,
                    },
                )
                detail_count = 14 if group_index == 1 else 13
                detail_offset = 0 if group_index == 1 else 14
                for detail_index in range(1, detail_count + 1):
                    account, _ = ChartOfAccount.objects.get_or_create(
                        company=company,
                        code=f"TST-{prefix}-{detail_offset + detail_index:03d}",
                        defaults={
                            "name_ar": f"{label} - حساب تفصيلي {(group_index - 1) * 27 + detail_index:03d}",
                            "nature": nature, "parent": group,
                            "is_group": False, "allow_posting": True,
                        },
                    )
                    posting_accounts.append(account)
        seed_accounts = ChartOfAccount.objects.filter(company=company, code__startswith="TST-")
        if seed_accounts.count() != 150 or len(posting_accounts) != 135:
            raise CommandError("The test chart does not contain exactly 150 seed accounts.")

        unit, _ = UnitOfMeasure.objects.get_or_create(
            company=company, code="TST-EA",
            defaults={"name_ar": "قطعة", "symbol": "قطعة", "decimal_places": 2},
        )
        category, _ = ProductCategory.objects.get_or_create(
            company=company, code="TST-GOODS",
            defaults={"name_ar": "أصناف اختبارية"},
        )
        warehouses = []
        for branch in branches:
            warehouse, _ = Warehouse.objects.get_or_create(
                company=company, code=f"TST-WH-{branch.code[-2:]}",
                defaults={"branch": branch, "name_ar": f"مخزن {branch.name_ar}"},
            )
            warehouses.append(warehouse)

        products = []
        for index in range(1, 51):
            product, _ = Product.objects.get_or_create(
                company=company, code=f"TST-PRD-{index:03d}",
                defaults={
                    "category": category, "unit": unit,
                    "name_ar": f"صنف اختبار {index:03d}",
                    "product_type": Product.ProductType.GOODS,
                    "purchase_price": Decimal("80") + index,
                    "sale_price": Decimal("120") + index,
                    "min_stock": Decimal("10"),
                },
            )
            products.append(product)

        customers = []
        suppliers = []
        for index in range(1, 101):
            customer, _ = Customer.objects.get_or_create(
                company=company, code=f"TST-CUS-{index:03d}",
                defaults={
                    "name_ar": f"عميل اختبار {index:03d}",
                    "customer_type": Customer.CustomerType.COMPANY,
                    "credit_limit": Decimal("50000"),
                    "payment_terms_days": 30,
                },
            )
            supplier, _ = Supplier.objects.get_or_create(
                company=company, code=f"TST-SUP-{index:03d}",
                defaults={
                    "name_ar": f"مورد اختبار {index:03d}",
                    "supplier_type": Supplier.SupplierType.COMPANY,
                    "credit_limit": Decimal("75000"),
                    "payment_terms_days": 30,
                },
            )
            customers.append(customer)
            suppliers.append(supplier)

        departments = []
        positions = []
        for index, branch in enumerate(branches, start=1):
            department, _ = Department.objects.get_or_create(
                company=company, code=f"TST-DEP-{index:02d}",
                defaults={"name_ar": f"إدارة الفرع {index}", "branch": branch},
            )
            position, _ = JobPosition.objects.get_or_create(
                company=company, code=f"TST-POS-{index:02d}",
                defaults={"name_ar": f"موظف إداري {index}", "department": department},
            )
            departments.append(department)
            positions.append(position)

        employees = []
        for index in range(1, 101):
            branch_index = (index - 1) % 5
            employee, _ = Employee.objects.get_or_create(
                company=company, code=f"TST-EMP-{index:03d}",
                defaults={
                    "full_name_ar": f"موظف اختبار {index:03d}",
                    "branch": branches[branch_index],
                    "department": departments[branch_index],
                    "position": positions[branch_index],
                    "hire_date": "2022-01-01",
                    "basic_salary": Decimal("7000") + Decimal(index * 100),
                    "currency": currency,
                },
            )
            employees.append(employee)

        sales_orders = 0
        purchase_orders = 0
        for index in range(1, 101):
            branch_index = (index - 1) % 5
            order_date = f"2026-{(index - 1) // 28 + 1:02d}-{(index - 1) % 28 + 1:02d}"
            sales_order, _ = SalesOrder.objects.get_or_create(
                company=company, order_number=f"TST-SO-{index:04d}",
                defaults={
                    "customer": customers[(index - 1) % len(customers)],
                    "warehouse": warehouses[branch_index],
                    "order_date": order_date,
                    "requested_delivery_date": order_date,
                    "notes": "مستند اختبار - مسودة",
                },
            )
            sales_line, line_created = SalesOrderLine.objects.get_or_create(
                order=sales_order, product=products[(index - 1) % len(products)],
                defaults={
                    "quantity": Decimal(1 + index % 8),
                    "unit_price": products[(index - 1) % len(products)].sale_price,
                    "tax_rate": Decimal("0"),
                },
            )
            if line_created:
                sales_line.calculate()
                sales_line.save()
                sales_order.net_total = sales_line.net_amount
                sales_order.tax_total = sales_line.tax_amount
                sales_order.grand_total = sales_line.total_amount
                sales_order.save(update_fields=("net_total", "tax_total", "grand_total", "updated_at"))
            sales_orders += 1

            purchase_order, _ = PurchaseOrder.objects.get_or_create(
                company=company, order_number=f"TST-PO-{index:04d}",
                defaults={
                    "supplier": suppliers[(index - 1) % len(suppliers)],
                    "warehouse": warehouses[branch_index],
                    "order_date": order_date,
                    "expected_date": order_date,
                    "notes": "مستند اختبار - مسودة",
                },
            )
            PurchaseOrderLine.objects.get_or_create(
                order=purchase_order, product=products[(index - 1) % len(products)],
                defaults={
                    "quantity": Decimal(2 + index % 10),
                    "unit_price": products[(index - 1) % len(products)].purchase_price,
                    "tax_rate": Decimal("0"),
                },
            )
            purchase_orders += 1

        payroll_cycle, _ = PayrollCycle.objects.get_or_create(
            company=company, period_start="2026-01-01", period_end="2026-01-31",
            defaults={"payment_date": "2026-01-31"},
        )
        basic_component, _ = PayrollComponent.objects.get_or_create(
            company=company, code="TST-BASIC",
            defaults={
                "name_ar": "الراتب الأساسي - اختبار",
                "kind": PayrollComponent.Kind.EARNING,
                "method": PayrollComponent.Method.FIXED,
            },
        )
        for employee in employees:
            salary = employee.basic_salary
            result, _ = PayrollResult.objects.get_or_create(
                cycle=payroll_cycle, employee=employee,
                defaults={
                    "basic_salary_snapshot": salary,
                    "earnings_total": salary,
                    "employee_deductions_total": Decimal("0"),
                    "employer_share_total": Decimal("0"),
                    "employer_share_display_addition": Decimal("0"),
                    "employer_share_display_offset": Decimal("0"),
                    "net_pay": salary,
                    "company_cost": salary,
                    "calculation_snapshot": {"seed": "admrail-loadtest", "status": "fixture"},
                },
            )
            PayrollResultLine.objects.get_or_create(
                result=result, code_snapshot="TST-BASIC",
                defaults={
                    "component": basic_component,
                    "name_snapshot": "الراتب الأساسي",
                    "kind_snapshot": PayrollComponent.Kind.EARNING,
                    "amount": salary,
                },
            )

        treasury_accounts = []
        for index, branch in enumerate(branches):
            cash_account = posting_accounts[index]
            treasury, _ = TreasuryAccount.objects.get_or_create(
                company=company, code=f"TST-CASH-{index + 1:02d}",
                defaults={
                    "branch": branch, "account": cash_account,
                    "kind": TreasuryAccount.Kind.CASH,
                    "name_ar": f"خزينة {branch.name_ar}",
                    "currency_code": currency.code,
                },
            )
            treasury_accounts.append(treasury)

        for index in range(1, 101):
            branch_index = (index - 1) % 5
            TreasuryTransaction.objects.get_or_create(
                company=company, document_number=f"TST-TR-{index:04d}",
                defaults={
                    "branch": branches[branch_index],
                    "fiscal_year": fiscal_year,
                    "source_account": treasury_accounts[branch_index],
                    "counter_account": posting_accounts[108 + branch_index],
                    "kind": TreasuryTransaction.Kind.RECEIPT,
                    "transaction_date": "2026-01-15",
                    "amount": Decimal("500") + Decimal(index * 10),
                    "description": "سند قبض تجريبي - مسودة",
                    "cash_flow_category": TreasuryTransaction.CashFlowCategory.OPERATING,
                },
            )

        summary = {
            "company": company.code,
            "company_created": created,
            "branches": len(branches),
            "accounts": seed_accounts.count(),
            "products": Product.objects.filter(company=company, code__startswith="TST-PRD-").count(),
            "customers": Customer.objects.filter(company=company, code__startswith="TST-CUS-").count(),
            "suppliers": Supplier.objects.filter(company=company, code__startswith="TST-SUP-").count(),
            "employees": Employee.objects.filter(company=company, code__startswith="TST-EMP-").count(),
            "sales_orders": SalesOrder.objects.filter(company=company, order_number__startswith="TST-SO-").count(),
            "purchase_orders": PurchaseOrder.objects.filter(company=company, order_number__startswith="TST-PO-").count(),
            "payroll_results": PayrollResult.objects.filter(cycle=payroll_cycle).count(),
            "treasury_transactions": TreasuryTransaction.objects.filter(company=company, document_number__startswith="TST-TR-").count(),
        }
        expected = {
            "branches": 5, "accounts": 150, "products": 50, "customers": 100,
            "suppliers": 100, "employees": 100, "sales_orders": 100,
            "purchase_orders": 100, "payroll_results": 100, "treasury_transactions": 100,
        }
        mismatches = {key: (summary[key], value) for key, value in expected.items() if summary[key] != value}
        if mismatches:
            raise CommandError(f"Seed verification failed (actual, expected): {mismatches}")
        self.stdout.write(self.style.SUCCESS(f"AdmRail load-test data ready: {summary}"))
