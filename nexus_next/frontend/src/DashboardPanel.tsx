/*
 * لوحة المؤشرات المالية: مؤشرات فعلية حسب الفترة والفرع مع مقارنة بفترة مساوية سابقة.
 * يمنع تجاهل الطلبات القديمة حتى لا تختلط نتائج الشركات أو الفروع عند سرعة التنقل.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { formatMoney } from "./formatters";
import { api, salesApi, purchasingApi, treasuryApi, stockApi, type BalanceSheetReport, type IncomeStatementReport, type CustomerAging, type SupplierAging, type Branch, type TreasuryLiquiditySummary, type InventoryReconciliation } from "./api";

type Props = {
  companyId: number | null;
  currency: string;
  branches: Branch[];
  onNavigate: (section: "income-statement" | "balance-sheet" | "sales-workflow" | "purchasing" | "treasury" | "inventory") => void;
};

const formatDisplayDate = (value: string) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value;
};
const money = (value?: string | number | null, currency = "") => {
  if (value === undefined || value === null || value === "") return "—";
  return `${formatMoney(value)} ${currency}`.trim();
};
const localDate = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
const monthStart = (date: Date) => localDate(new Date(date.getFullYear(), date.getMonth(), 1));
const shiftDate = (value: string, days: number) => {
  const [year, month, day] = value.split("-").map(Number);
  return localDate(new Date(year, month - 1, day + days, 12));
};
// المقارنة تكون مع الفترة السابقة بنفس عدد الأيام، وليس الشهر السابق كاملًا دائمًا.
const previousPeriod = (from: string, to: string) => {
  const [fy, fm, fd] = from.split("-").map(Number);
  const [ty, tm, td] = to.split("-").map(Number);
  const days = Math.round((Date.UTC(ty, tm - 1, td) - Date.UTC(fy, fm - 1, fd)) / 86400000) + 1;
  const priorTo = shiftDate(from, -1);
  return { from: shiftDate(priorTo, -days + 1), to: priorTo };
};

// لوحة المؤشرات المالية ومقارنة الفترات وعرض اختصارات الانتقال للتفاصيل.
export default function DashboardPanel({ companyId, currency, branches, onNavigate }: Props) {
  const today = localDate(new Date());
  const [from, setFrom] = useState(monthStart(new Date()));
  const [to, setTo] = useState(today);
  const [branchId, setBranchId] = useState("");
  const [income, setIncome] = useState<IncomeStatementReport | null>(null);
  const [priorIncome, setPriorIncome] = useState<IncomeStatementReport | null>(null);
  const [balance, setBalance] = useState<BalanceSheetReport | null>(null);
  const [customers, setCustomers] = useState<CustomerAging | null>(null);
  const [suppliers, setSuppliers] = useState<SupplierAging | null>(null);
  const [liquidity, setLiquidity] = useState<TreasuryLiquiditySummary | null>(null);
  const [inventory, setInventory] = useState<InventoryReconciliation | null>(null);
  const [appliedFilters, setAppliedFilters] = useState<{ from: string; to: string; branchId: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestSequence = useRef(0);

  const prior = useMemo(() => previousPeriod(from, to), [from, to]);
  const selectedBranch = branches.find((branch) => branch.id === Number(branchId));

  // تحميل القوائم والسيولة والمخزون وأعمار الديون بنفس الشركة والفرع.
  const load = async () => {
    const requestId = ++requestSequence.current;
    if (!companyId) {
      setAppliedFilters(null);
      setBusy(false);
      setError("");
      return;
    }
    if (!from || !to || from > to) {
      setAppliedFilters(null);
      setBusy(false);
      setError("راجع نطاق التاريخ قبل تحديث المؤشرات.");
      return;
    }
    const branch = branchId ? Number(branchId) : undefined;
    setBusy(true);
    setError("");
    setAppliedFilters(null);
    try {
      const [incomeNow, incomeBefore, balanceNow, customerAging, supplierAging] = await Promise.all([
        api.incomeStatement(companyId, from, to, branch),
        api.incomeStatement(companyId, prior.from, prior.to, branch),
        api.balanceSheet(companyId, to, branch),
        salesApi.customerAging(companyId, to, undefined, branch),
        purchasingApi.supplierAging(companyId, to, branch),
      ]);
      const [liquidityResult, inventoryResult] = await Promise.allSettled([
        treasuryApi.liquiditySummary(companyId, to, branch),
        stockApi.reconciliation(companyId, branch),
      ]);
      if (requestId !== requestSequence.current) return;
      setIncome(incomeNow);
      setPriorIncome(incomeBefore);
      setBalance(balanceNow);
      setCustomers(customerAging);
      setSuppliers(supplierAging);
      setLiquidity(liquidityResult.status === "fulfilled" ? liquidityResult.value : null);
      setInventory(inventoryResult.status === "fulfilled" ? inventoryResult.value : null);
      setAppliedFilters({ from, to, branchId });
    } catch (reason) {
      if (requestId !== requestSequence.current) return;
      setError(reason instanceof Error ? reason.message : "تعذر تحميل مؤشرات الأداء المالي.");
    } finally {
      if (requestId === requestSequence.current) setBusy(false);
    }
  };

  useEffect(() => {
    void load();
    return () => { requestSequence.current += 1; };
  }, [companyId]);

  const filtersMatch = appliedFilters?.from === from && appliedFilters?.to === to && appliedFilters?.branchId === branchId;
  const cards: { label: string; value?: string | number | null; previous?: string | number | null; note?: string; action: () => void }[] = [
    { label: "إيرادات الفترة", value: income?.revenue_total, previous: priorIncome?.revenue_total, action: () => onNavigate("income-statement") },
    { label: "مجمل الربح", value: income?.gross_profit, previous: priorIncome?.gross_profit, action: () => onNavigate("income-statement") },
    { label: "صافي الربح", value: income?.net_profit, previous: priorIncome?.net_profit, action: () => onNavigate("income-statement") },
    { label: "مصروفات الفترة", value: income?.expenses_total, previous: priorIncome?.expenses_total, action: () => onNavigate("income-statement") },
    { label: "النقدية والبنوك", value: liquidity?.total_base_balance, note: "الرصيد الدفتري حتى تاريخ نهاية الفترة", action: () => onNavigate("treasury") },
    { label: "قيمة المخزون الحالية", value: inventory?.stock_value, note: inventory ? (inventory.is_reconciled ? "متطابق مع حساب المخزون" : `فرق المطابقة: ${money(inventory.difference, currency)}`) : "غير متاح", action: () => onNavigate("inventory") },
    { label: "إجمالي الأصول", value: balance?.total_assets, action: () => onNavigate("balance-sheet") },
    { label: "الالتزامات", value: balance?.total_liabilities, action: () => onNavigate("balance-sheet") },
    { label: "مديونية العملاء", value: customers?.totals.total_due, action: () => onNavigate("sales-workflow") },
    { label: "مستحقات الموردين", value: suppliers?.totals.total_due, action: () => onNavigate("purchasing") },
  ];
  const changePercent = (current?: string | number | null, previous?: string | number | null) => {
    if (current === undefined || current === null || previous === undefined || previous === null || Number(previous) === 0) return "—";
    const change = ((Number(current) - Number(previous)) / Math.abs(Number(previous))) * 100;
    return `${change > 0 ? "+" : ""}${change.toFixed(1)}%`;
  };

  const chartItems = [
    {label:"الإيرادات",value:Number(income?.revenue_total||0),tone:"revenue"},
    {label:"المصروفات",value:Number(income?.expenses_total||0),tone:"expenses"},
    {label:"مجمل الربح",value:Number(income?.gross_profit||0),tone:"gross"},
    {label:"صافي الربح",value:Number(income?.net_profit||0),tone:"net"},
  ];
  const chartMax = Math.max(1,...chartItems.map(item=>Math.abs(item.value)));
  const formatChange = (current?:string|number|null, previous?:string|number|null) => {
    if(current===undefined||current===null||previous===undefined||previous===null||Number(previous)===0)return "لا توجد مقارنة";
    const change=((Number(current)-Number(previous))/Math.abs(Number(previous)))*100;
    return `${change>0?"+":""}${change.toFixed(1)}% عن الفترة السابقة`;
  };

  return <section className="work-panel finance-dashboard">
    <div className="dashboard-hero">
      <div className="dashboard-hero-copy">
        <span className="dashboard-overline"><i/> لوحة الإدارة المالية</span>
        <h2>صورة واضحة لأداء شركتك</h2>
        <p>{selectedBranch ? `مؤشرات فرع ${selectedBranch.name_ar}` : "ملخص موحد لكل الفروع المسموح بها"} · الأرقام من الحركات المرحلة فقط</p>
      </div>
      <div className="dashboard-hero-side">
        <span className={`dashboard-live-state ${busy?"is-loading":""}`}><i/>{busy?"جارٍ تحديث البيانات":"البيانات محدثة"}</span>
        <strong dir="ltr">{formatDisplayDate(to)}</strong>
        <small>تاريخ نهاية التقرير</small>
      </div>
      <div className="dashboard-hero-decoration" aria-hidden="true"><span/><span/><span/></div>
    </div>

    <div className="dashboard-filter-bar">
      <div className="dashboard-filter-title"><strong>نطاق التقرير</strong><span>حدد الفترة والفرع</span></div>
      <label><span className="dashboard-date-label">من تاريخ <small>يوم / شهر / سنة</small></span><input dir="ltr" type="date" value={from} max={to} onChange={e=>setFrom(e.target.value)}/></label>
      <label><span className="dashboard-date-label">إلى تاريخ <small>يوم / شهر / سنة</small></span><input dir="ltr" type="date" value={to} min={from} max={today} onChange={e=>setTo(e.target.value)}/></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">كل الفروع</option>{branches.map(branch=><option key={branch.id} value={branch.id}>{branch.name_ar} ({branch.code})</option>)}</select></label>
      <button aria-label="تحديث المؤشرات" className="primary-button dashboard-refresh" type="button" disabled={busy||!companyId||from>to} onClick={()=>void load()}><span>↻</span>{busy?"جارٍ التحديث":"تحديث المؤشرات"}</button>
    </div>

    {error&&<div className="error-banner">{error}</div>}
    {!companyId&&<div className="empty-state">اختر شركة لعرض المؤشرات المالية.</div>}
    {companyId&&!filtersMatch&&!busy&&!error&&<div className="empty-state">تم تغيير الفلاتر. اضغط تحديث المؤشرات لعرض الأرقام المطابقة.</div>}

    {filtersMatch&&<>
      <div className="dashboard-section-heading"><div><span>01 / الأداء المالي</span><h3>المؤشرات الرئيسية</h3><p>القيمة الحالية ومقارنتها بالفترة السابقة المماثلة</p></div><span className="dashboard-currency">{currency||"العملة الأساسية"}</span></div>
      <div className="data-table-wrap dashboard-kpi-table-wrap">
        <table className="dashboard-kpi-table">
          <thead><tr><th>المؤشر</th><th>القيمة</th><th>المقارنة أو الملاحظة</th><th>الإجراء</th></tr></thead>
          <tbody>
            {cards.map((card,index)=><tr key={card.label}>
              <td><span className="dashboard-kpi-table-label"><i>{["↗","◈","✦","−","▤","▦","◇","⇄","♙","♧"][index]}</i>{card.label}</span></td>
              <td className="dashboard-kpi-table-value">{busy?"…":money(card.value,currency)}</td>
              <td>{card.previous!==undefined?formatChange(card.value,card.previous):card.note||"—"}</td>
              <td><button type="button" className="subtle-button dashboard-kpi-table-action" onClick={card.action}>عرض التفاصيل ←</button></td>
            </tr>)}
          </tbody>
        </table>
      </div>

      <div className="dashboard-content-grid">
        <section className="dashboard-chart-panel">
          <div className="dashboard-panel-heading"><div><span>02 / تحليل الفترة</span><h3>قراءة سريعة للأداء</h3><p>مقارنة أحجام المؤشرات المالية داخل الفترة</p></div><span className="dashboard-chart-mark">FINANCE</span></div>
          <div className="dashboard-chart">
            {chartItems.map(item=><div className="dashboard-chart-row" key={item.label}>
              <div className="dashboard-chart-label"><span>{item.label}</span><strong>{money(item.value,currency)}</strong><span className="dashboard-chart-percent">{(Math.abs(item.value)/chartMax*100).toFixed(0)}%</span></div>
              <div className="dashboard-chart-track" role="img" aria-label={`${item.label}: ${(Math.abs(item.value)/chartMax*100).toFixed(0)}% من أعلى قيمة`}><i className={item.tone} style={{width:`${Math.max(0,Math.min(100,Math.abs(item.value)/chartMax*100))}%`}}/></div>
            </div>)}
          </div>
          <p className="dashboard-chart-footnote">الأعمدة نسبية إلى أكبر قيمة ظاهرة، وليست توقعات أو بيانات تقديرية.</p>
        </section>
        <section className="dashboard-balance-panel">
          <div className="dashboard-panel-heading"><div><span>03 / المركز المالي</span><h3>ملخص الميزانية</h3><p>كما في {to}</p></div><i>◫</i></div>
          {balance?<div className="dashboard-balance-list">
            <div><span>إجمالي الأصول</span><strong>{money(balance.total_assets,currency)}</strong></div>
            <div><span>إجمالي الالتزامات</span><strong>{money(balance.total_liabilities,currency)}</strong></div>
            <div><span>حقوق الملكية</span><strong>{money(balance.total_equity,currency)}</strong></div>
            <div className="dashboard-balance-total"><span>فرق الميزانية</span><strong>{money(balance.difference,currency)}</strong></div>
          </div>:<div className="table-empty">لا تتوفر بيانات الميزانية حاليًا.</div>}
          <button className="subtle-button" type="button" onClick={()=>onNavigate("balance-sheet")}>فتح القوائم المالية ←</button>
        </section>
      </div>

      <div className="dashboard-section-heading dashboard-aging-heading"><div><span>04 / إدارة السيولة والذمم</span><h3>متابعة العملاء والموردين</h3><p>أعمار الأرصدة المستحقة حتى تاريخ التقرير</p></div></div>
      <div className="data-table-wrap dashboard-aging-table-wrap">
        <table className="dashboard-aging-table">
          <thead><tr><th>البيان</th><th>غير مستحق</th><th>1–30 يوم</th><th>31–60 يوم</th><th>61–90 يوم</th><th>أكثر من 90 يوم</th><th>الإجمالي</th><th>التفاصيل</th></tr></thead>
          <tbody>
            <tr><td>مديونية العملاء</td><td>{money(customers?.totals.not_due,currency)}</td><td>{money(customers?.totals["1_30"],currency)}</td><td>{money(customers?.totals["31_60"],currency)}</td><td>{money(customers?.totals["61_90"],currency)}</td><td>{money(customers?.totals.over_90,currency)}</td><td className="dashboard-kpi-table-value">{money(customers?.totals.total_due,currency)}</td><td><button className="subtle-button dashboard-kpi-table-action" onClick={()=>onNavigate("sales-workflow")}>التفاصيل ←</button></td></tr>
            <tr><td>مستحقات الموردين</td><td>{money(suppliers?.totals.not_due,currency)}</td><td>{money(suppliers?.totals["1_30"],currency)}</td><td>{money(suppliers?.totals["31_60"],currency)}</td><td>{money(suppliers?.totals["61_90"],currency)}</td><td>{money(suppliers?.totals.over_90,currency)}</td><td className="dashboard-kpi-table-value">{money(suppliers?.totals.total_due,currency)}</td><td><button className="subtle-button dashboard-kpi-table-action" onClick={()=>onNavigate("purchasing")}>التفاصيل ←</button></td></tr>
          </tbody>
        </table>
      </div>
      <div className="dashboard-quick-actions"><span>انتقال سريع</span><button onClick={()=>onNavigate("balance-sheet")}>القوائم المالية</button><button onClick={()=>onNavigate("sales-workflow")}>المبيعات والتحصيل</button><button onClick={()=>onNavigate("purchasing")}>المشتريات والموردون</button><button onClick={()=>onNavigate("treasury")}>الخزينة والبنوك</button><button onClick={()=>onNavigate("inventory")}>المخزون</button></div>
    </>}
    <p className="asset-report-note">المقارنة مع الفترة السابقة مباشرة وبنفس عدد الأيام. القيم غير المحملة تظهر بشرطة بدلًا من صفر حتى لا تُفهم على أنها أرصدة فعلية.</p>
  </section>;
}
