type NavigationItem = { id: string };

const accountantSections = new Set([
  "overview",
  "journals",
  "accounts",
  "cost-centers",
  "fiscal-years",
  "accruals",
  "treasury",
  "fixed-assets",
  "trial-balance",
  "balance-sheet",
  "income-statement",
  "general-ledger",
  "equity-changes",
  "cash-flow-activity",
  "cash-flow-direct",
  "cash-flow-indirect",
  "expense-analysis",
  "party-statements",
  "operational-reconciliation",
  "tax",
  "about",
  "my-account",
]);

const sectionModules: Record<string, string> = {
  journals: "accounting",
  accounts: "accounting",
  "cost-centers": "accounting",
  "fiscal-years": "accounting",
  accruals: "accounting",
  customers: "customers",
  "sales-workflow": "sales",
  suppliers: "suppliers",
  purchasing: "purchasing",
  inventory: "inventory",
  treasury: "treasury",
  "fixed-assets": "fixed_assets",
  hr: "hr",
  "trial-balance": "reports",
  "balance-sheet": "reports",
  "income-statement": "reports",
  "general-ledger": "reports",
  "equity-changes": "reports",
  "cash-flow-activity": "reports",
  "cash-flow-direct": "reports",
  "cash-flow-indirect": "reports",
  "expense-analysis": "reports",
  "party-statements": "reports",
  "operational-reconciliation": "reports",
  tax: "tax",
  approvals: "approvals",
  setup: "setup",
};

const hrOnlyRoles = new Set([
  "hr_manager",
  "hr_officer",
  "payroll_officer",
  "attendance_officer",
  "hr_auditor",
  "employee",
]);

export function filterNavigationForRole<T extends NavigationItem>(
  navigation: T[],
  role: string | null,
  moduleDenials: Record<string, string[]> = {},
): T[] {
  let roleNavigation = navigation;

  if (role === "accountant") {
    roleNavigation = navigation.filter((item) => accountantSections.has(item.id));
  } else if (role === "warehouse_clerk" || role === "warehouse_manager") {
    roleNavigation = navigation.filter((item) =>
      ["inventory", "about", "my-account"].includes(item.id),
    );
  } else if (role === "internal_auditor") {
    roleNavigation = navigation.filter(
      (item) =>
        !["hr", "setup", "backup", "approvals", "access"].includes(item.id) ||
        item.id === "my-account",
    );
  } else if (role === "purchasing_manager" || role === "purchasing_officer") {
    roleNavigation = navigation.filter((item) =>
      ["purchasing", "suppliers", "inventory", "about", "my-account"].includes(item.id),
    );
  } else if (role === "sales_manager" || role === "sales_officer") {
    roleNavigation = navigation.filter((item) =>
      ["sales-workflow", "customers", "inventory", "about", "my-account"].includes(item.id),
    );
  } else if (hrOnlyRoles.has(role || "")) {
    const canReviewHrAudit = role === "hr_manager" || role === "hr_auditor";
    roleNavigation = navigation.filter(
      (item) =>
        item.id === "hr" ||
        item.id === "about" ||
        item.id === "my-account" ||
        (canReviewHrAudit && item.id === "audit"),
    );
  }

  return roleNavigation.filter((item) => {
    const module = sectionModules[item.id];
    const moduleVisible = !module || !(moduleDenials[module] || []).includes("view");
    const screenVisible = !(moduleDenials[`screen:${item.id}`] || []).includes("view");
    return moduleVisible && screenVisible;
  });
}
