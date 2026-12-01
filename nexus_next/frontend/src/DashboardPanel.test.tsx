// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import DashboardPanel from "./DashboardPanel";

const fetchMock = vi.fn();

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  };
}

function dashboardPayload(url: string) {
  if (url.includes("income-statement")) return {
    company: 1, date_from: "2026-11-01", date_to: "2026-11-28",
    revenues: [], cost_of_sales: [], operating_and_other_expenses: [],
    revenue_total: "1000", cost_of_sales_total: "400", gross_profit: "600",
    expenses_total: "200", net_profit: "400", note: "",
  };
  if (url.includes("balance-sheet")) return {
    company: 1, as_of: "2026-11-28", assets: [], liabilities: [], equity: [],
    total_assets: "5000", total_liabilities: "2000", total_equity: "3000",
    liabilities_and_equity: "5000", difference: "0", current_year_profit: "400",
  };
  if (url.includes("customer-aging")) return {
    company: 1, as_of: "2026-11-28", customer_filter: null, branch_filter: null,
    totals: { not_due: "10", "1_30": "20", "31_60": "30", "61_90": "40", over_90: "50", total_due: "150", unallocated_advances: "0" },
    customers: [],
  };
  if (url.includes("supplier-aging")) return {
    company: 1, as_of: "2026-11-28",
    totals: { not_due: "5", "1_30": "10", "31_60": "15", "61_90": "20", over_90: "25", total_due: "75" },
    suppliers: [],
  };
  if (url.includes("liquidity-summary")) return {
    company: 1, as_of: "2026-11-28", base_currency: "EGP", branch: null,
    scope: "company", total_base_balance: "800", note: "", accounts: [],
  };
  if (url.includes("reconciliation")) return {
    company: 1, currency: "EGP", currency_decimal_places: 2, rounding_tolerance: "0.01",
    reconciliation_status: "matched", branch: null, branch_code: "", branch_name: "",
    scope_branch_ids: [], scope_note: "", account_id: 10, account_code: "1300",
    account_name: "المخزون", stock_value: "900", gl_balance: "900",
    difference: "0", is_reconciled: true, basis: "valuation_layers",
  };
  throw new Error(`Unexpected dashboard request: ${url}`);
}

describe("DashboardPanel", () => {
  beforeEach(() => {
    // Keep date-dependent dashboard defaults aligned with the fixed report fixtures.
    vi.setSystemTime(new Date(2026, 10, 28, 12));
    fetchMock.mockReset();
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => jsonResponse(dashboardPayload(String(input))));
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });

  it("loads cash and inventory KPIs with the financial statements", async () => {
    render(<DashboardPanel companyId={1} currency="EGP" branches={[]} onNavigate={() => {}} />);

    expect(await screen.findByText("النقدية والبنوك")).toBeInTheDocument();
    expect(screen.getByText("قراءة سريعة للأداء")).toBeInTheDocument();
    expect(screen.getByText("28/11/2026")).toBeInTheDocument();
    expect(screen.getAllByText("يوم / شهر / سنة")).toHaveLength(2);
    expect(screen.getByRole("img", { name: /الإيرادات: 100%/ })).toBeInTheDocument();
    expect(screen.getByText("ملخص الميزانية")).toBeInTheDocument();
    expect(screen.getByText("قيمة المخزون الحالية")).toBeInTheDocument();
    expect(screen.getByText("متطابق مع حساب المخزون")).toBeInTheDocument();
    expect(screen.getAllByRole("table")).toHaveLength(2);
    expect(screen.getByText("المقارنة أو الملاحظة")).toBeInTheDocument();
    expect(screen.getAllByText("مديونية العملاء")).toHaveLength(2);
    expect(screen.getAllByText("مستحقات الموردين")).toHaveLength(2);
    expect(fetchMock).toHaveBeenCalledTimes(7);
  });

  it("hides stale figures after filters change and applies the selected branch on refresh", async () => {
    const branches = [{ id: 5, company: 1, code: "BR-05", name_ar: "فرع الاختبار", is_active: true }];
    render(<DashboardPanel companyId={1} currency="EGP" branches={branches} onNavigate={() => {}} />);
    expect(await screen.findByText("النقدية والبنوك")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("الفرع"), { target: { value: "5" } });
    expect(screen.getByText(/تم تغيير الفلاتر/)).toBeInTheDocument();
    expect(screen.queryByText("قيمة المخزون الحالية")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "تحديث المؤشرات" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(14));
    const refreshedUrls = fetchMock.mock.calls.slice(7).map(([url]) => new URL(String(url), "http://localhost"));
    expect(refreshedUrls.every((url) => url.searchParams.get("branch") === "5")).toBe(true);
    expect(await screen.findByText("قيمة المخزون الحالية")).toBeInTheDocument();
  });

  it("keeps core financial indicators visible when optional cash or stock summaries are unavailable", async () => {
    fetchMock.mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("liquidity-summary") || url.includes("reconciliation")) return jsonResponse({ detail: "ليس لديك صلاحية." }, 403);
      return jsonResponse(dashboardPayload(url));
    });
    render(<DashboardPanel companyId={1} currency="EGP" branches={[]} onNavigate={() => {}} />);

    expect(await screen.findByText("إيرادات الفترة")).toBeInTheDocument();
    expect(screen.getByText("قيمة المخزون الحالية")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
