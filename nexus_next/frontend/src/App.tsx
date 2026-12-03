/*
 * نقطة تجميع واجهة Admrail ERP v2: إدارة الشركة والفرع والسنة المالية والتنقل بين الوحدات.
 * يحمل الشاشات الكبيرة عند الحاجة، ويربط مكونات المبيعات والمشتريات والتقارير والحسابات.
 */
import { lazy, Suspense, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import LoginPanel from "./LoginPanel";
import AdmIcon, { type AdmIconName } from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";
import OwnerPortalPanel from "./OwnerPortalPanel";
import AboutPanel from "./AboutPanel";
import AccountSettingsPanel from "./AccountSettingsPanel";
import { formatMoney, sumDecimalToFixed } from "./formatters";
import { api, authApi, salesApi, purchasingApi, treasuryApi, type Account, type Branch, type Company, type FiscalYear, type Journal, type TrialBalance, type CustomerAging, type SupplierAging, type CashFlowReport, type DirectCashFlowReport, type IndirectCashFlowReport, type BalanceSheetReport, type IncomeStatementReport, type GeneralLedgerReport, type EquityChangesReport, type TaxCode, type ThemePreference, type CostCenter, type CompanyMembership, type SessionUser } from "./api";
const BackupPanel = lazy(() => import("./BackupPanel"));
const CustomersPanel = lazy(() => import("./CustomersPanel"));
const SuppliersPanel = lazy(() => import("./SuppliersPanel"));
const PurchasingPanel = lazy(() => import("./PurchasingPanel"));
const SalesPanel = lazy(() => import("./SalesPanel"));
const InventoryPanel = lazy(() => import("./InventoryPanel"));
const TreasuryPanel = lazy(() => import("./TreasuryPanel"));
const FixedAssetsPanel = lazy(() => import("./FixedAssetsPanel"));
const DashboardPanel = lazy(() => import("./DashboardPanel"));
const PartyStatementsPanel = lazy(() => import("./PartyStatementsPanel"));
const OperationalReconciliationPanel = lazy(() => import("./OperationalReconciliationPanel"));
const SystemMonitorPanel = lazy(() => import("./SystemMonitorPanel"));
const DiscountApprovalsPanel = lazy(() => import("./DiscountApprovalsPanel"));
const CompanyAccessPanel = lazy(() => import("./CompanyAccessPanel"));
const CompanySetupPanel = lazy(() => import("./CompanySetupPanel"));
const AccountsPanel = lazy(() => import("./AccountsPanel"));
const CostCentersPanel = lazy(() => import("./CostCentersPanel"));
const FiscalYearsPanel = lazy(() => import("./FiscalYearsPanel"));
const AccrualsPanel = lazy(() => import("./AccrualsPanel"));
const ExpenseAnalysisPanel = lazy(() => import("./ExpenseAnalysisPanel"));
const HrPayrollPanel = lazy(() => import("./HrPayrollPanel"));
const panelFallback = <section className="work-panel"><div className="table-empty">جارٍ تحميل الشاشة…</div></section>;

const cursorFromPageLink = (link: string | null) => {
  if (!link) return null;
  try { return new URL(link, window.location.origin).searchParams.get("cursor"); }
  catch { return null; }
};

// استخدام التاريخ المحلي بدل UTC حتى لا يتغير اليوم عند التشغيل في مناطق زمنية مختلفة.
const localISODate = () => {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

type Section = "overview" | "journals" | "accounts" | "cost-centers" | "fiscal-years" | "accruals" | "trial-balance" | "balance-sheet" | "income-statement" | "general-ledger" | "equity-changes" | "cash-flow-activity" | "cash-flow-direct" | "cash-flow-indirect" | "expense-analysis" | "party-statements" | "operational-reconciliation" | "tax" | "backup" | "customers" | "sales-workflow" | "suppliers" | "purchasing" | "inventory" | "treasury" | "fixed-assets" | "hr" | "setup" | "audit" | "approvals" | "access" | "about" | "my-account";
type DraftLine = { account: string; debit: string; credit: string; description: string; cost_center: string };

// تجهيز ملف CSV للتنزيل مع تنسيق القيم وحماية النصوص من كسر الأعمدة.
function downloadCsv(filename: string, headers: string[], rows: (string | number)[][]) {
  const safe = (value: string | number) => {
    const text = String(value ?? "");
    const protectedText = /^[=+@-]/.test(text) || text.startsWith("\t") || text.startsWith("\r") ? "'" + text : text;
    return '"' + protectedText.replace(/"/g, '""') + '"';
  };
  const csv = "\uFEFF" + [headers, ...rows].map(row => row.map(safe).join(";")).join("\r\n");
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url; link.download = filename; link.style.display = "none";
  document.body.appendChild(link); link.click(); link.remove();
  URL.revokeObjectURL(url);
}

const navigation: { id: Section; label: string; icon: string; group: string }[] = [
  { id: "overview", label: "نظرة عامة", icon: "dashboard", group: "الرئيسية" },
  { id: "journals", label: "قيود اليومية", icon: "journal", group: "المحاسبة" },
  { id: "accounts", label: "دليل الحسابات", icon: "accounts", group: "المحاسبة" },
  { id: "cost-centers", label: "مراكز التكلفة", icon: "cost-centers", group: "المحاسبة" },
  { id: "fiscal-years", label: "السنوات المالية والإقفال", icon: "calendar", group: "المحاسبة" },
  { id: "accruals", label: "التسويات الدورية والاستحقاقات", icon: "refresh", group: "المحاسبة" },
  { id: "customers", label: "العملاء", icon: "customers", group: "المبيعات" },
  { id: "sales-workflow", label: "دورة المبيعات", icon: "sales", group: "المبيعات" },
  { id: "suppliers", label: "الموردون", icon: "suppliers", group: "المشتريات" },
  { id: "purchasing", label: "دورة المشتريات", icon: "purchases", group: "المشتريات" },
  { id: "inventory", label: "المخزون والمستودعات", icon: "inventory", group: "المخزون" },
  { id: "treasury", label: "الخزينة والبنوك", icon: "treasury", group: "المالية" },
  { id: "fixed-assets", label: "الأصول الثابتة", icon: "assets", group: "المالية" },
  { id: "hr", label: "الموارد البشرية والمرتبات", icon: "hr", group: "الموارد البشرية" },
  { id: "trial-balance", label: "ميزان المراجعة", icon: "reports", group: "القوائم المالية" },
  { id: "balance-sheet", label: "قائمة المركز المالي", icon: "reports", group: "القوائم المالية" },
  { id: "income-statement", label: "قائمة الدخل", icon: "reports", group: "القوائم المالية" },
  { id: "cash-flow-direct", label: "التدفقات النقدية — الطريقة المباشرة", icon: "reports", group: "القوائم المالية" },
  { id: "cash-flow-indirect", label: "التدفقات النقدية — الطريقة غير المباشرة", icon: "reports", group: "القوائم المالية" },
  { id: "equity-changes", label: "التغيرات في حقوق الملكية", icon: "reports", group: "القوائم المالية" },
  { id: "general-ledger", label: "دفتر الأستاذ العام", icon: "journal", group: "القوائم المالية" },
  { id: "cash-flow-activity", label: "تحليل الحركات النقدية", icon: "reports", group: "تقارير أخرى" },
  { id: "expense-analysis", label: "تحليل المصروفات", icon: "reports", group: "تقارير أخرى" },
  { id: "party-statements", label: "كشوف حسابات العملاء والموردين", icon: "reports", group: "تقارير أخرى" },
  { id: "operational-reconciliation", label: "المطابقة التشغيلية", icon: "reports", group: "تقارير أخرى" },
  { id: "tax", label: "الضرائب والإقرارات", icon: "tax", group: "التقارير" },
  { id: "backup", label: "النسخ الاحتياطي", icon: "backup", group: "الإدارة" },
  { id: "setup", label: "إعدادات الشركة", icon: "settings", group: "الإدارة" },
  { id: "audit", label: "مركز مراقبة النظام", icon: "monitor", group: "الإدارة" },
  { id: "approvals", label: "الموافقات وحدود الخصم", icon: "approvals", group: "الإدارة" },
  { id: "access", label: "المستخدمون والصلاحيات", icon: "users", group: "الإدارة" },
  { id: "about", label: "حول البرنامج وحقوق الملكية", icon: "about", group: "الإدارة" },
  { id: "my-account", label: "حسابي وبياناتي", icon: "users", group: "الإدارة" },
];
const hrOnlyRoles: CompanyMembership["role"][] = [
  "hr_manager", "hr_officer", "payroll_officer", "attendance_officer", "hr_auditor", "employee",
];
const isHrOnlyRole = (role: CompanyMembership["role"] | null) => hrOnlyRoles.some((item) => item === role);
const operationalOnlyRoles: CompanyMembership["role"][] = ["warehouse_clerk", "warehouse_manager", "purchasing_manager", "purchasing_officer", "sales_manager", "sales_officer"];
const isOperationalOnlyRole = (role: CompanyMembership["role"] | null) => operationalOnlyRoles.includes(role as CompanyMembership["role"]);
const modules = [
  { title: "المحاسبة العامة", detail: "القيود، دليل الحسابات، مراكز التكلفة", icon: "accounts", tone: "blue", section: "accounts" as Section },
  { title: "المبيعات والعملاء", detail: "تسليم مخزني وفواتير وتحصيل وأرصدة", icon: "sales", tone: "violet", section: "sales-workflow" as Section },
  { title: "المشتريات والموردون", detail: "الموردون وأذون الاستلام وفواتير الموردين", icon: "purchases", tone: "cyan", section: "purchasing" as Section },
  { title: "المخزون والمستودعات", detail: "الأصناف والمجموعات ووحدات القياس والمخازن", icon: "inventory", tone: "amber", section: "inventory" as Section },
  { title: "المرتبات والموارد البشرية", detail: "ملفات الموظفين والحضور ودورات المرتبات", icon: "hr", tone: "green", section: "hr" as Section },
  { title: "الأصول الثابتة", detail: "تسجيل الأصول والإهلاك وربط القيود", icon: "assets", tone: "rose", section: "fixed-assets" as Section },
  { title: "الضرائب والإقرارات", detail: "تسوية ضريبة المدخلات والمخرجات وتجهيز الإقرار", icon: "tax", tone: "cyan", section: "tax" as Section },
];
const statusNames: Record<string, string> = { draft: "مسودة", posted: "مرحّل", reversed: "معكوس" };
const sourceNames: Record<string, string> = { manual: "يدوي", sales: "مبيعات", purchases: "مشتريات", payroll: "مرتبات", inventory: "مخزون", assets: "أصول", fx_revaluation: "إعادة تقييم عملة", opening: "افتتاحي", closing: "إقفال" };

// شاشة إعداد أكواد الضرائب: تحميل الأكواد وإضافة كود أو تعطيله للشركة.
function TaxCodeSettingsPanel({ companyId, country }: { companyId: number | null; country: "EG" | "SA" | undefined }) {
  const [items, setItems] = useState<TaxCode[]>([]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [category, setCategory] = useState<TaxCode["category"]>("standard");
  const [rate, setRate] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState(localISODate());
  const [effectiveTo, setEffectiveTo] = useState("");
  const [recoverable, setRecoverable] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const loadSequence = useRef(0);
  const load = async () => {
    const requestId = ++loadSequence.current;
    if (!companyId || !country) { setItems([]); return; }
    try {
      const nextItems = await api.taxCodes(companyId);
      if (requestId === loadSequence.current) setItems(nextItems.filter(item => item.country === country));
    } catch (reason) {
      if (requestId === loadSequence.current) setError(reason instanceof Error ? reason.message : "تعذر تحميل أكواد الضرائب.");
    }
  };
  useEffect(() => {
    loadSequence.current += 1;
    setItems([]); setError(""); setNotice("");
    void load();
    return () => { loadSequence.current += 1; };
  }, [companyId, country]);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!companyId || !country) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.createTaxCode({
        company: companyId, country, code: code.trim(), name_ar: name.trim(), category,
        rate: category === "standard" || category === "reverse_charge" ? rate : "0",
        effective_from: effectiveFrom, effective_to: effectiveTo || null,
        input_tax_recoverable: recoverable, is_active: true,
      });
      setCode(""); setName(""); setRate(""); setEffectiveTo("");
      setNotice("تم حفظ كود الضريبة وفترة سريانه.");
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر حفظ كود الضريبة."); }
    finally { setBusy(false); }
  };
  const deactivate = async (item: TaxCode) => {
    if (!window.confirm("تعطيل كود الضريبة؟ سيظل محفوظًا للمراجعة التاريخية.")) return;
    setBusy(true); setError(""); setNotice("");
    try { await api.deactivateTaxCode(item.id); setNotice("تم تعطيل الكود دون حذفه."); await load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تعطيل الكود."); }
    finally { setBusy(false); }
  };
  const initializePresets = async () => {
    if (!companyId || !country) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await api.initializeTaxPresets(companyId);
      setNotice(`تم تجهيز ${result.created.length} كود جديد، ويوجد ${result.existing.length} كود محفوظ مسبقًا. ${result.note}`);
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تجهيز أكواد الضرائب."); }
    finally { setBusy(false); }
  };
  const categoryNames: Record<TaxCode["category"], string> = {
    standard: "قياسية", zero_rated: "صفرية", exempt: "معفاة", out_of_scope: "خارج النطاق", reverse_charge: "احتساب عكسي",
  };
  return <section className="work-panel">
    <div className="work-panel-head"><div><h2>{country === "SA" ? "ضريبة القيمة المضافة السعودية" : country === "EG" ? "ضريبة القيمة المضافة المصرية" : "اختر شركة لعرض الضرائب"}</h2><p>{country === "SA" ? "إعداد أكواد VAT ومتطلبات الإقرار وفق قواعد هيئة الزكاة والضريبة والجمارك" : country === "EG" ? "إعداد أكواد VAT ومتطلبات الإقرار وفق قواعد مصلحة الضرائب المصرية" : "حدد شركة لعرض إعدادات الضرائب الخاصة بدولتها"} مع الاحتفاظ بكل إصدار حسب تاريخ سريانه</p></div><div className="report-actions"><span className="coming-soon">{country === "SA" ? "السعودية" : country === "EG" ? "مصر" : "اختر شركة"}</span><button type="button" className="subtle-button" disabled={!companyId || busy} onClick={() => void initializePresets()}>{busy ? "جارٍ التجهيز…" : <><AdmIcon name="refresh" size={16} /> تهيئة أكواد البداية</>}</button></div></div>
    {!companyId && <div className="empty-state">اختر الشركة أولًا لإدارة أكواد الضرائب.</div>}
    {companyId && <>
      <form className="journal-form" onSubmit={submit}>
        <label>كود الضريبة<input required maxLength={32} value={code} onChange={e => setCode(e.target.value)} placeholder="VAT-STD" /></label>
        <label>اسم الضريبة<input required maxLength={160} value={name} onChange={e => setName(e.target.value)} placeholder="ضريبة قيمة مضافة قياسية" /></label>
        <label>الفئة<select value={category} onChange={e => { const next = e.target.value as TaxCode["category"]; setCategory(next); if (next === "zero_rated" || next === "exempt" || next === "out_of_scope") setRate("0"); }}><option value="standard">خاضعة بالنسبة القياسية</option><option value="zero_rated">نسبة صفرية</option><option value="exempt">معفاة</option><option value="out_of_scope">خارج النطاق</option><option value="reverse_charge">احتساب عكسي</option></select></label>
        <label>النسبة %<input required type="number" min="0" max="100" step="0.0001" value={category === "zero_rated" || category === "exempt" || category === "out_of_scope" ? "0" : rate} disabled={category === "zero_rated" || category === "exempt" || category === "out_of_scope"} onChange={e => setRate(e.target.value)} /></label>
        <label>ساري من<input required type="date" value={effectiveFrom} onChange={e => setEffectiveFrom(e.target.value)} /></label>
        <label>ساري حتى<input type="date" value={effectiveTo} min={effectiveFrom} onChange={e => setEffectiveTo(e.target.value)} /></label>
        <label className="form-wide"><span><input type="checkbox" checked={recoverable} onChange={e => setRecoverable(e.target.checked)} /> ضريبة المدخلات قابلة للخصم عند انطباق الشروط</span></label>
        <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy || !country}>{busy ? "جارٍ الحفظ…" : <><AdmIcon name="add" size={16} /> إضافة كود ضريبي</>}</button><button type="button" className="subtle-button" disabled={busy} onClick={() => void load()}><AdmIcon name="refresh" size={16} /> تحديث القائمة</button></div>
      </form>
      {error && <div className="error-banner">{error}</div>}
      {notice && <div className="success-banner">{notice}</div>}
      <div className="data-table-wrap"><table><thead><tr><th>الكود</th><th>الاسم</th><th>الفئة</th><th>النسبة</th><th>السريان</th><th>مدخلات قابلة للخصم</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>
        {items.map(item => <tr key={item.id}><td className="code-cell">{item.code}</td><td>{item.name_ar}</td><td>{categoryNames[item.category]}</td><td>{Number(item.rate).toLocaleString("ar-EG", {maximumFractionDigits:4})}%</td><td>{item.effective_from} إلى {item.effective_to || "مفتوح"}</td><td>{item.input_tax_recoverable ? "نعم" : "لا"}</td><td>{item.is_active ? "نشط" : "معطل"}</td><td>{item.is_active && <button type="button" className="subtle-button" disabled={busy} onClick={() => void deactivate(item)}><AdmIcon name="disable" size={16} /> تعطيل</button>}</td></tr>)}
        {!items.length && <tr><td colSpan={8}>لا توجد أكواد ضريبية معرفة لهذه الشركة.</td></tr>}
      </tbody></table></div>
      <p className="asset-report-note">لا يتم تثبيت نسبة قانونية تلقائيًا؛ أدخل النسب المعتمدة لشركتك وتواريخ سريانها بعد مراجعة التشريعات السارية. الإعدادات لا تتصل بمصلحة الضرائب أو هيئة الزكاة.</p>
    </>}
  </section>;
}

// شاشة الإقرار الضريبي: تجميع بيانات الفترة والفرع وعرض ملخص ضريبة القيمة المضافة.
function VATReturnPanel({ companyId, country }: { companyId: number | null; country: "EG" | "SA" | undefined }) {
  const today = localISODate();
  const [from, setFrom] = useState(new Date().getFullYear() + "-01-01");
  const [to, setTo] = useState(today);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [report, setReport] = useState<Awaited<ReturnType<typeof api.vatReturn>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestSequence = useRef(0);
  const load = async () => {
    if (!companyId || !country) return;
    const requestId = ++requestSequence.current;
    setBusy(true); setError("");
    try {
      const nextReport = await api.vatReturn(companyId, from, to, branchId ? Number(branchId) : undefined);
      if (requestId !== requestSequence.current) return;
      if (nextReport.company !== companyId || nextReport.country !== country) {
        setReport(null);
        setError("بيانات التقرير لا تطابق الشركة أو الدولة المحددتين؛ أعد تحميل التقرير.");
        return;
      }
      setReport(nextReport);
    } catch (reason) {
      if (requestId === requestSequence.current) {
        setReport(null);
        setError(reason instanceof Error ? reason.message : "تعذر تحميل تقرير ضريبة القيمة المضافة.");
      }
    } finally {
      if (requestId === requestSequence.current) setBusy(false);
    }
  };
  useEffect(() => {
    let active = true;
    requestSequence.current += 1;
    setReport(null);
    setError("");
    setBranchId("");
    setBranches([]);
    if (!companyId) return () => { active = false; };
    api.branches(companyId).then(items => { if (active) setBranches(items); })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : "تعذر تحميل الفروع."); });
    return () => { active = false; requestSequence.current += 1; };
  }, [companyId, country]);
  useEffect(() => { if (companyId && country && from && to && from <= to) void load(); }, [companyId, country, branchId]);
  const currentReport = report && report.company === companyId && report.country === country ? report : null;
  const money = (value: string) => formatMoney(value);
  const countryLabel = country === "SA" ? "السعودية" : country === "EG" ? "مصر" : "—";
  const categoryNames: Record<string, string> = {
    standard: "قياسية", zero_rated: "صفرية", exempt: "معفاة", out_of_scope: "خارج النطاق",
    reverse_charge: "احتساب عكسي", legacy_unclassified: "نسبة قديمة غير مصنفة",
  };
  const rows = currentReport ? [
    ...currentReport.sales.by_code.map(row => [countryLabel, "مبيعات", row.tax_code || "بدون كود", categoryNames[row.category] || row.category, row.tax_rate, row.taxable_base, row.tax_amount, "—", row.gross_amount]),
    ...currentReport.purchases.by_code.map(row => [countryLabel, "مشتريات", row.tax_code || "بدون كود", categoryNames[row.category] || row.category, row.tax_rate, row.taxable_base, row.tax_amount, row.recoverable_tax_amount, row.gross_amount]),
  ] : [];
  return <div className="asset-reports">
    <div className="work-panel-head"><div><h2>{country === "SA" ? "تسوية ضريبة القيمة المضافة السعودية" : country === "EG" ? "تسوية ضريبة القيمة المضافة المصرية" : "اختر شركة لعرض الضرائب"}</h2><p>مراجعة المبيعات والمشتريات حسب أكواد الدولة وتصنيفها ونسبة السريان والفترة والفرع</p></div><div className="report-actions">
      <button type="button" className="subtle-button" disabled={!currentReport} onClick={() => currentReport && downloadCsv(`vat-reconciliation-${country === "SA" ? "saudi" : "egypt"}-${currentReport.date_from}-${currentReport.date_to}.csv`, ["الدولة", "النوع", "كود الضريبة", "التصنيف", "النسبة %", "الوعاء", "قيمة الضريبة", "القابل للخصم", "الإجمالي"], rows)}>تصدير CSV (Excel)</button>
      <button type="button" className="subtle-button" disabled={!currentReport} onClick={(event) => { const target = event.currentTarget.closest(".asset-reports"); if (target) { target.classList.add("print-active"); window.print(); target.classList.remove("print-active"); } }}>طباعة / PDF</button>
      <button type="button" className="primary-button" disabled={busy || !companyId || !from || !to || from > to} onClick={() => void load()}>{busy ? "جارٍ الفحص…" : "تحديث التقرير"}</button>
    </div></div>
    <div className="asset-report-filters">
      <label>من تاريخ<input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
      <label>إلى تاريخ<input type="date" value={to} onChange={e => setTo(e.target.value)} /></label>
      <label>الفرع<select value={branchId} onChange={e => setBranchId(e.target.value)}><option value="">كل الفروع المسموح بها</option>{branches.map(item => <option key={item.id} value={item.id}>{item.name_ar} ({item.code})</option>)}</select></label>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {currentReport && <>
      <div className="asset-cashflow-totals">
        <span>وعاء المبيعات: {money(currentReport.sales.taxable_base)} {currentReport.currency}</span>
        <span>ضريبة المخرجات: {money(currentReport.output_tax)} {currentReport.currency}</span>
        <span>وعاء المشتريات: {money(currentReport.purchases.taxable_base)} {currentReport.currency}</span>
        <span>ضريبة المدخلات القابلة للخصم: {money(currentReport.input_tax)} {currentReport.currency}</span>
        <b>صافي الضريبة المستحقة: {money(currentReport.net_tax_payable)} {currentReport.currency}</b>
      </div>
      <div className="asset-cashflow-totals">
        <span>المخرجات — الفواتير: {money(currentReport.ledger_reconciliation.output_tax_from_invoices)} / الأستاذ: {money(currentReport.ledger_reconciliation.output_tax_gl_net_credit)} {currentReport.currency}</span>
        <span>المدخلات القابلة للخصم — الفواتير: {money(currentReport.ledger_reconciliation.recoverable_input_tax_from_invoices)} / الأستاذ: {money(currentReport.ledger_reconciliation.input_tax_gl_net_debit)} {currentReport.currency}</span>
        <b>فرق صافي الضريبة: {money(currentReport.ledger_reconciliation.net_tax_difference)} {currentReport.currency}</b>
      </div>
      {(!currentReport.ledger_reconciliation.output_account_configured || !currentReport.ledger_reconciliation.input_account_configured) && <div className="error-banner">اربط حساب ضريبة المخرجات وحساب ضريبة المدخلات من شاشة أدوار الحسابات قبل اعتماد التسوية.</div>}
      {(Number(currentReport.ledger_reconciliation.output_tax_difference) !== 0 || Number(currentReport.ledger_reconciliation.input_tax_difference) !== 0) && <div className="error-banner">يوجد اختلاف بين ضريبة الفواتير وحركة حسابات الضريبة في دفتر الأستاذ؛ راجع القيود قبل تجهيز الإقرار.</div>}
      {(Number(currentReport.unclassified_tax.sales_amount) !== 0 || Number(currentReport.unclassified_tax.purchase_amount) !== 0) && <div className="error-banner">توجد ضريبة على فواتير قديمة بلا كود ضريبي مصنف. ضريبة المشتريات غير المصنفة مستبعدة من المدخلات القابلة للخصم تلقائيًا. مبيعات غير مصنفة: {money(currentReport.unclassified_tax.sales_amount)}، مشتريات غير مصنفة: {money(currentReport.unclassified_tax.purchase_amount)}.</div>}
      <div className="data-table-wrap"><table><thead><tr><th>الدولة</th><th>النوع</th><th>الكود</th><th>التصنيف</th><th>النسبة</th><th>الوعاء</th><th>الضريبة</th><th>القابل للخصم</th><th>الإجمالي</th></tr></thead><tbody>
        {currentReport.sales.by_code.map((row, index) => <tr key={`s-${row.tax_code_id ?? "legacy"}-${row.tax_rate}-${index}`}><td>{countryLabel}</td><td>مبيعات</td><td>{row.tax_code || "بدون كود"}</td><td>{categoryNames[row.category] || row.category}</td><td>{row.tax_rate}%</td><td>{money(row.taxable_base)}</td><td>{money(row.tax_amount)}</td><td>—</td><td>{money(row.gross_amount)}</td></tr>)}
        {currentReport.purchases.by_code.map((row, index) => <tr key={`p-${row.tax_code_id ?? "legacy"}-${row.tax_rate}-${index}`}><td>{countryLabel}</td><td>مشتريات</td><td>{row.tax_code || "بدون كود"}</td><td>{categoryNames[row.category] || row.category}</td><td>{row.tax_rate}%</td><td>{money(row.taxable_base)}</td><td>{money(row.tax_amount)}</td><td>{money(row.recoverable_tax_amount)}</td><td>{money(row.gross_amount)}</td></tr>)}
        {!rows.length && <tr><td colSpan={9}>لا توجد فواتير ضريبية مرحلة في الفترة المحددة.</td></tr>}
      </tbody></table></div>
      <p className="asset-currentReport-note">{currentReport.note}</p>
    </>}
  </div>;
}

// تقرير التدفقات النقدية: تحميل وعرض حركة النقد للفترة المختارة.
function CashFlowReportPanel({ companyId }: { companyId: number | null }) {
  const today = localISODate();
  const [from, setFrom] = useState(new Date().getFullYear()+"-01-01");
  const [to, setTo] = useState(today);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [report, setReport] = useState<CashFlowReport|null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try { setReport(await treasuryApi.cashFlow(companyId, from, to, branchId ? Number(branchId) : undefined)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل التدفقات النقدية."); }
    finally { setBusy(false); }
  };
  useEffect(() => {
    if (!companyId) { setBranches([]); setBranchId(""); return; }
    api.branches(companyId).then(items => { setBranches(items); setBranchId(""); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "تعذر تحميل الفروع."));
  }, [companyId]);
  useEffect(() => { void load(); }, [companyId, branchId]);
  return <div className="asset-reports">
    <div className="work-panel-head"><div><h2>التدفقات النقدية حسب النشاط</h2><p>الحركات النقدية المرحلة، مع فصل الأنشطة التشغيلية والاستثمارية والتمويلية</p></div><div className="report-actions"><button type="button" className="subtle-button" disabled={!report} onClick={()=>report&&downloadCsv(`cash-flow-${report.date_from||from}-${report.date_to||to}.csv`,["التاريخ","المستند","البيان","الفرع","النشاط","القيمة","رقم القيد"],report.rows.map(x=>[x.date,x.document_number,x.description,x.branch,x.category,x.signed_amount,x.journal_entry||""]))}>تصدير CSV (Excel)</button><button type="button" className="subtle-button" onClick={(event)=>{const target=event.currentTarget.closest(".asset-reports");if(target){target.classList.add("print-active");window.print();target.classList.remove("print-active");}}}>طباعة / PDF</button><button className="primary-button" disabled={busy || !companyId} onClick={()=>void load()}>{busy?"جارٍ التحميل…":"تحديث التقرير"}</button></div></div>
    <div className="asset-report-filters">
      <label>من تاريخ<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label>إلى تاريخ<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">كل الفروع المسموح بها</option>{branches.map(item=><option key={item.id} value={item.id}>{item.name_ar} ({item.code})</option>)}</select></label>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {report && <>
      <div className="asset-cashflow-totals">{report.categories.map(item=><span key={item.category}>{item.label}: صافي {Number(item.net).toLocaleString("ar-EG",{maximumFractionDigits:2})} · داخل {Number(item.inflows).toLocaleString("ar-EG",{maximumFractionDigits:2})} · خارج {Number(item.outflows).toLocaleString("ar-EG",{maximumFractionDigits:2})}</span>)}<b>صافي التدفق: {Number(report.net_cash_flow).toLocaleString("ar-EG",{maximumFractionDigits:2})}</b></div>
      <p className="asset-report-note">{report.note}</p>
      <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>المستند</th><th>البيان</th><th>الفرع</th><th>النشاط</th><th>القيمة</th><th>القيد</th></tr></thead><tbody>{report.rows.map(row=><tr key={row.id}><td>{row.date}</td><td>{row.document_number}</td><td>{row.description}</td><td>{row.branch}</td><td>{row.category==="investing"?"استثماري":row.category==="financing"?"تمويلي":"تشغيلي"}</td><td>{formatMoney(row.signed_amount)}</td><td>{row.journal_entry||"—"}</td></tr>)}</tbody></table>{!report.rows.length&&<div className="table-empty">لا توجد حركات نقدية مرحلة في الفترة المحددة.</div>}</div>
    </>}
  </div>;
}


// قائمة التدفقات النقدية بالطريقة المباشرة من المقبوضات والمدفوعات الفعلية.
function DirectCashFlowStatementPanel({ companyId }: { companyId: number | null }) {
  const today = localISODate();
  const [from, setFrom] = useState(new Date().getFullYear()+"-01-01");
  const [to, setTo] = useState(today);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [report, setReport] = useState<DirectCashFlowReport|null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try { setReport(await treasuryApi.directCashFlow(companyId, from, to, branchId ? Number(branchId) : undefined)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل قائمة التدفقات المباشرة."); }
    finally { setBusy(false); }
  };
  useEffect(() => {
    if (!companyId) { setBranches([]); setBranchId(""); return; }
    api.branches(companyId).then(items => { setBranches(items); setBranchId(""); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "تعذر تحميل الفروع."));
  }, [companyId]);
  useEffect(() => { void load(); }, [companyId, branchId]);
  const money = (value: string) => formatMoney(value);
  const exportRows = report ? [
    ["رصيد النقدية أول الفترة",report.opening_cash_balance,"",""],
    ...report.sections.map(x=>[x.label,x.cash_receipts,x.cash_payments,x.net_cash_flow]),
    ["صافي التدفقات النقدية من الأنشطة",report.net_change_in_cash,"",report.net_change_in_cash],
    ["أثر تغير أسعار صرف العملات الأجنبية",report.effect_of_exchange_rate_changes,"",report.effect_of_exchange_rate_changes],
    ["صافي الزيادة/النقص في النقدية",report.net_increase_decrease_in_cash,"",report.net_increase_decrease_in_cash],
    ...report.exchange_rate_effect_details.map(x=>[`${x.event_type==="reversal"?"عكس إعادة تقييم":"إعادة تقييم"} — ${x.event_date} — ${x.account_code} — ${x.currency}`,x.difference,"",x.journal_number]),
    ["رصيد النقدية آخر الفترة",report.closing_cash_balance,"",""],
    ["رصيد الأستاذ آخر الفترة",report.ledger_closing_cash_balance,"",""],
    ["فرق رصيد الإقفال",report.closing_balance_difference,"",""],
    ...report.sections.flatMap(section=>section.details.map(x=>[`تفصيل — ${section.label} — ${x.counter_account_code||"بدون كود"} — ${x.counter_account_name}`,x.inflows,x.outflows,""])),
    ...report.non_cash_investing_transactions.map(x=>[`إفصاح غير نقدي — ${x.invoice_number} — ${x.asset_name}`,x.cash_paid_during_period,x.unpaid_at_period_end,x.gross_amount]),
  ] : [];
  return <div className="asset-reports">
    <div className="work-panel-head"><div><h2>قائمة التدفقات النقدية — الطريقة المباشرة</h2><p>المقبوضات والمدفوعات الفعلية حسب النشاط والحساب المقابل، مع مطابقة النقدية بالأستاذ</p></div><div className="report-actions"><button type="button" className="subtle-button" disabled={!report} onClick={()=>report&&downloadCsv(`direct-cash-flow-${report.date_from}-${report.date_to}.csv`,["البند","المقبوضات","المدفوعات","صافي التدفق / الإجمالي"],exportRows)}>تصدير CSV (Excel)</button><button type="button" className="subtle-button" onClick={(event)=>{const target=event.currentTarget.closest(".asset-reports");if(target){target.classList.add("print-active");window.print();target.classList.remove("print-active");}}}>طباعة / PDF</button><button className="primary-button" disabled={busy || !companyId} onClick={()=>void load()}>{busy?"جارٍ التحميل…":"تحديث القائمة"}</button></div></div>
    <div className="asset-report-filters">
      <label>من تاريخ<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label>إلى تاريخ<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">كل الفروع المسموح بها</option>{branches.map(item=><option key={item.id} value={item.id}>{item.name_ar} ({item.code})</option>)}</select></label>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {report && <>
      <div className="asset-cashflow-totals">
        <span>التشغيل: {money(report.operating_cash_flow)}</span>
        <span>الاستثمار: {money(report.investing_cash_flow)}</span>
        <span>التمويل: {money(report.financing_cash_flow)}</span>
        <span>صافي التدفقات من الأنشطة: {money(report.net_change_in_cash)}</span>
        <span>أثر تغير أسعار الصرف: {money(report.effect_of_exchange_rate_changes)}</span>
        <b>صافي الزيادة/النقص في النقدية: {money(report.net_increase_decrease_in_cash)}</b>
      </div>
      <div className="asset-cashflow-totals">
        <span>رصيد النقدية أول الفترة: {money(report.opening_cash_balance)}</span>
        <b>رصيد النقدية آخر الفترة: {money(report.closing_cash_balance)}</b>
      </div>
      <div className="asset-cashflow-totals">
        <span>رصيد الأستاذ آخر الفترة: {money(report.ledger_closing_cash_balance)}</span>
        <span>التغير النقدي بالأستاذ: {money(report.ledger_cash_change)}</span>
        <b>فرق مطابقة التدفقات: {money(report.reconciliation_difference)}</b>
        <b>فرق رصيد الإقفال: {money(report.closing_balance_difference)}</b>
      </div>
      {(Number(report.reconciliation_difference)!==0 || Number(report.closing_balance_difference)!==0) && <div className="error-banner">يوجد فرق بين التدفقات المباشرة وأرصدة النقدية والبنوك في الأستاذ؛ راجع الحركات غير المسجلة أو التصنيفات قبل اعتماد القائمة.</div>}
      {!!report.uncategorized_counterparty_transactions.length && <div className="error-banner">توجد حركات نقدية بلا حساب مقابل؛ يلزم استكمال بياناتها قبل اعتماد القائمة.</div>}
      {report.sections.map(section=><section key={section.category}>
        <h3>{section.label}</h3>
        <div className="asset-cashflow-totals"><span>المقبوضات: {money(section.cash_receipts)}</span><span>المدفوعات: {money(section.cash_payments)}</span><b>الصافي: {money(section.net_cash_flow)}</b></div>
        <div className="data-table-wrap"><table><thead><tr><th>الحساب المقابل</th><th>مقبوضات</th><th>مدفوعات</th></tr></thead><tbody>
          {section.details.map((row,index)=><tr key={`${row.counter_account_id||"none"}-${row.kind}-${index}`}><td>{row.counter_account_code||"—"} — {row.counter_account_name}</td><td>{money(row.inflows)}</td><td>{money(row.outflows)}</td></tr>)}
          {!section.details.length&&<tr><td colSpan={3}>لا توجد حركات في هذا النشاط.</td></tr>}
        </tbody></table></div>
      </section>)}
      <h3>أثر تغير أسعار صرف العملات الأجنبية على النقدية</h3>
      <div className="data-table-wrap"><table><thead><tr><th>نوع الحدث</th><th>تاريخ الحدث</th><th>حساب الخزينة</th><th>العملة</th><th>المبلغ الأجنبي</th><th>سعر الصرف</th><th>أثر الصرف</th><th>رقم القيد</th></tr></thead><tbody>
        {report.exchange_rate_effect_details.map(row=><tr key={`${row.account_id}-${row.event_type}-${row.event_date}-${row.journal_number}`}><td>{row.event_type==="reversal"?"عكس إعادة تقييم":"إعادة تقييم"}</td><td>{row.event_date}{row.event_type==="reversal"?<small> أصل التقييم: {row.original_revaluation_date}</small>:null}</td><td>{row.account_code} — {row.account_name}</td><td>{row.currency}</td><td>{money(row.foreign_amount)}</td><td>{row.rate}</td><td>{money(row.difference)}</td><td>{row.journal_number}{row.event_type==="reversal"?<small> أصل: {row.original_journal_number}</small>:null}</td></tr>)}
        {!report.exchange_rate_effect_details.length&&<tr><td colSpan={8}>لا يوجد أثر لإعادة تقييم العملات الأجنبية على النقدية خلال الفترة.</td></tr>}
      </tbody></table></div>
      <h3>الإفصاح عن الاستثمارات غير النقدية</h3>
      <div className="data-table-wrap"><table><thead><tr><th>الفاتورة / الأصل</th><th>القيمة الإجمالية</th><th>مدفوع خلال الفترة</th><th>غير مسدد بنهاية الفترة</th></tr></thead><tbody>
        {report.non_cash_investing_transactions.map(row=><tr key={row.invoice_number}><td>{row.invoice_number} — {row.asset_name} — {row.supplier_name}</td><td>{money(row.gross_amount)}</td><td>{money(row.cash_paid_during_period)}</td><td>{money(row.unpaid_at_period_end)}</td></tr>)}
        {!report.non_cash_investing_transactions.length&&<tr><td colSpan={4}>لا توجد مشتريات أصول غير نقدية للإفصاح عنها في الفترة.</td></tr>}
      </tbody></table></div>
      <p className="asset-report-note">{report.note}</p>
    </>}
  </div>;
}

// تقرير التدفقات النقدية بالطريقة غير المباشرة مع تسوية صافي الربح إلى النقد.
function IndirectCashFlowReportPanel({ companyId }: { companyId: number | null }) {
  const today = localISODate();
  const [from, setFrom] = useState(new Date().getFullYear()+"-01-01");
  const [to, setTo] = useState(today);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [report, setReport] = useState<IndirectCashFlowReport|null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try { setReport(await treasuryApi.indirectCashFlow(companyId, from, to, branchId ? Number(branchId) : undefined)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل القائمة غير المباشرة."); }
    finally { setBusy(false); }
  };
  useEffect(() => {
    if (!companyId) { setBranches([]); setBranchId(""); return; }
    api.branches(companyId).then(items => { setBranches(items); setBranchId(""); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "تعذر تحميل الفروع."));
  }, [companyId]);
  useEffect(() => { void load(); }, [companyId, branchId]);
  const money = (value: string) => formatMoney(value);
  return <div className="asset-reports">
    <div className="work-panel-head"><div><h2>قائمة التدفقات النقدية — الطريقة غير المباشرة</h2><p>صافي الربح والتعديلات غير النقدية ورأس المال العامل ثم الاستثمار والتمويل</p></div><div className="report-actions"><button type="button" className="subtle-button" disabled={!report} onClick={()=>report&&downloadCsv(`indirect-cash-flow-${report.date_from}-${report.date_to}.csv`,["البند","القيمة","ملاحظات"],[["صافي الربح",report.net_profit,""],["تعديلات غير نقدية",report.non_cash_adjustments.net,""],["التدفقات التشغيلية",report.operating_cash_flow,""],["التدفقات الاستثمارية",report.investing_cash_flow,""],["التدفقات التمويلية",report.financing_cash_flow,""],["صافي التدفقات من الأنشطة",report.net_change_in_cash,""],["أثر تغير أسعار الصرف",report.effect_of_exchange_rate_changes,""],["صافي الزيادة/النقص في النقدية",report.net_increase_decrease_in_cash,""],["رصيد أول الفترة",report.opening_cash_balance,""],["رصيد آخر الفترة",report.closing_cash_balance,""],["الرصيد الختامي بالدفاتر",report.ledger_closing_cash_balance,""],["التغير النقدي بالدفاتر",report.ledger_cash_change,""],["فرق المطابقة",report.reconciliation_difference,""],["فرق رصيد الإقفال",report.closing_balance_difference,""],...report.exchange_rate_effect_details.map(x=>[`${x.event_type==="reversal"?"عكس إعادة تقييم":"إعادة تقييم"} — ${x.event_date} — ${x.account_code} — ${x.currency}`,x.difference,x.journal_number]),...report.working_capital.map(x=>[`رأس مال عامل — ${x.role} — ${x.account_code}`,x.cash_flow_adjustment,x.account_name]),...report.investing_transactions.map(x=>[`استثمار — ${x.document_number}`,x.amount,x.description]),...report.financing_transactions.map(x=>[`تمويل — ${x.document_number}`,x.amount,x.description])])}>تصدير CSV (Excel)</button><button type="button" className="subtle-button" onClick={(event)=>{const target=event.currentTarget.closest(".asset-reports");if(target){target.classList.add("print-active");window.print();target.classList.remove("print-active");}}}>طباعة / PDF</button><button className="primary-button" disabled={busy || !companyId} onClick={()=>void load()}>{busy?"جارٍ التحميل…":"تحديث القائمة"}</button></div></div>
    <div className="asset-report-filters">
      <label>من تاريخ<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label>إلى تاريخ<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">كل الفروع المسموح بها</option>{branches.map(item=><option key={item.id} value={item.id}>{item.name_ar} ({item.code})</option>)}</select></label>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {report && <>
      <div className="asset-cashflow-totals">
        <span>صافي الربح: {money(report.net_profit)}</span>
        <span>تعديلات تشغيلية: {money(report.operating_adjustments)}</span>
        <b>صافي التشغيل: {money(report.operating_cash_flow)}</b>
        <span>الاستثمار: {money(report.investing_cash_flow)}</span>
        <span>التمويل: {money(report.financing_cash_flow)}</span>
        <b>صافي التدفقات من الأنشطة: {money(report.net_change_in_cash)}</b>
        <span>أثر تغير أسعار الصرف: {money(report.effect_of_exchange_rate_changes)}</span>
        <b>صافي الزيادة/النقص في النقدية: {money(report.net_increase_decrease_in_cash)}</b>
      </div>
      <div className="asset-cashflow-totals">
        <span>رصيد أول الفترة: {money(report.opening_cash_balance)}</span>
        <span>رصيد آخر الفترة: {money(report.closing_cash_balance)}</span>
        <span>الرصيد الختامي بالدفاتر: {money(report.ledger_closing_cash_balance)}</span>
        <span>تغير النقدية بالدفاتر: {money(report.ledger_cash_change)}</span>
        <b>فرق المطابقة: {money(report.reconciliation_difference)}</b>
        <span>فرق رصيد الإقفال: {money(report.closing_balance_difference)}</span>
      </div>
      <div className="asset-report-note">{report.note}</div>
      <h3>أثر تغير أسعار صرف العملات الأجنبية على النقدية</h3>
      <div className="data-table-wrap"><table><thead><tr><th>نوع الحدث</th><th>تاريخ الحدث</th><th>حساب الخزينة</th><th>العملة</th><th>المبلغ الأجنبي</th><th>سعر الصرف</th><th>أثر الصرف</th><th>رقم القيد</th></tr></thead><tbody>
        {report.exchange_rate_effect_details.map(row=><tr key={`${row.account_id}-${row.event_type}-${row.event_date}-${row.journal_number}`}><td>{row.event_type==="reversal"?"عكس إعادة تقييم":"إعادة تقييم"}</td><td>{row.event_date}{row.event_type==="reversal"?<small> أصل التقييم: {row.original_revaluation_date}</small>:null}</td><td>{row.account_code} — {row.account_name}</td><td>{row.currency}</td><td>{money(row.foreign_amount)}</td><td>{row.rate}</td><td>{money(row.difference)}</td><td>{row.journal_number}{row.event_type==="reversal"?<small> أصل: {row.original_journal_number}</small>:null}</td></tr>)}
        {!report.exchange_rate_effect_details.length&&<tr><td colSpan={8}>لا يوجد أثر لإعادة تقييم العملات الأجنبية على النقدية خلال الفترة.</td></tr>}
      </tbody></table></div>
      {!!report.missing_account_roles.length && <div className="error-banner">أدوار حسابات غير مربوطة: {report.missing_account_roles.join("، ")}</div>}
      <h3>تسويات رأس المال العامل</h3>
      <div className="data-table-wrap"><table><thead><tr><th>الدور</th><th>الحساب</th><th>رصيد أول المدة</th><th>رصيد آخر المدة</th><th>التغير</th><th>تأثيره النقدي</th></tr></thead><tbody>
        {report.working_capital.map(row=><tr key={row.role}><td>{row.role}</td><td>{row.account_code} — {row.account_name}</td><td>{money(row.opening_balance)}</td><td>{money(row.closing_balance)}</td><td>{money(row.change)}</td><td>{money(row.cash_flow_adjustment)}</td></tr>)}
      </tbody></table>{!report.working_capital.length&&<div className="table-empty">اربط أدوار الحسابات أولًا لعرض تسويات رأس المال العامل.</div>}</div>
      <h3>التعديلات غير النقدية</h3>
      <div className="asset-cashflow-totals"><span>الإهلاك: {money(report.non_cash_adjustments.depreciation)}</span><span>خسائر الاستبعاد: {money(report.non_cash_adjustments.disposal_loss)}</span><span>أرباح الاستبعاد: {money(report.non_cash_adjustments.disposal_gain)}</span><b>صافي التعديلات: {money(report.non_cash_adjustments.net)}</b></div>
    </>}
  </div>;
}


// شاشة القوائم المالية: الميزانية وقائمة الدخل والتفاصيل وروابط الأستاذ والقيود.
function FinancialStatementsPanel({ companyId, view = "balance" }: { companyId: number | null; view?: "balance" | "income" }) {
  const today = localISODate();
  const [from, setFrom] = useState(new Date().getFullYear()+"-01-01");
  const [to, setTo] = useState(today);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [balance, setBalance] = useState<BalanceSheetReport|null>(null);
  const [priorBalance, setPriorBalance] = useState<BalanceSheetReport|null>(null);
  const [income, setIncome] = useState<IncomeStatementReport|null>(null);
  const [priorIncome, setPriorIncome] = useState<IncomeStatementReport|null>(null);
  const [selectedLedger, setSelectedLedger] = useState<GeneralLedgerReport|null>(null);
  const [ledgerBusy, setLedgerBusy] = useState(false);
  const [ledgerError, setLedgerError] = useState("");
  const [selectedJournal, setSelectedJournal] = useState<Journal|null>(null);
  const [journalBusy, setJournalBusy] = useState(false);
  const [journalError, setJournalError] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try {
      const shiftYear = (value: string) => {
        const [year, month, day] = value.split("-").map(Number);
        const targetYear = year - 1;
        const lastDay = new Date(Date.UTC(targetYear, month, 0)).getUTCDate();
        return `${targetYear}-${String(month).padStart(2,"0")}-${String(Math.min(day,lastDay)).padStart(2,"0")}`;
      };
      const priorFrom = shiftYear(from), priorTo = shiftYear(to), priorAsOf = shiftYear(to);
      const branch = branchId ? Number(branchId) : undefined;
      const [balanceData, priorBalanceData, incomeData, priorIncomeData] = await Promise.all([
        api.balanceSheet(companyId, to, branch),
        api.balanceSheet(companyId, priorAsOf, branch),
        api.incomeStatement(companyId, from, to, branch),
        api.incomeStatement(companyId, priorFrom, priorTo, branch),
      ]);
      setBalance(balanceData); setPriorBalance(priorBalanceData);
      setIncome(incomeData); setPriorIncome(priorIncomeData);
      setSelectedLedger(null); setSelectedJournal(null);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل القوائم المالية."); }
    finally { setBusy(false); }
  };
  useEffect(() => {
    if (!companyId) { setBranches([]); setBranchId(""); return; }
    api.branches(companyId).then(items => { setBranches(items); setBranchId(""); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "تعذر تحميل الفروع."));
  }, [companyId]);
  useEffect(() => { void load(); }, [companyId, branchId]);
  const money = (value: string) => formatMoney(value);
  const openLedger = async (accountId: number | null) => {
    if (!companyId || accountId === null || !balance) return;
    setLedgerBusy(true); setLedgerError(""); setSelectedJournal(null);
    try {
      setSelectedLedger(await api.generalLedger(companyId, accountId, from, balance.as_of, branchId ? Number(branchId) : undefined));
    } catch (reason) { setLedgerError(reason instanceof Error ? reason.message : "تعذر فتح دفتر الأستاذ."); }
    finally { setLedgerBusy(false); }
  };
  const openJournal = async (journalId: number) => {
    setJournalBusy(true); setJournalError("");
    try { setSelectedJournal(await api.journalDetail(journalId)); }
    catch (reason) { setJournalError(reason instanceof Error ? reason.message : "تعذر فتح القيد."); }
    finally { setJournalBusy(false); }
  };
  const rows = (items: {account_id:number|null;code:string;name_ar:string;balance:string}[], previous: BalanceSheetReport["assets"]) => {
    const priorByCode = new Map(previous.map(item=>[item.code,item]));
    const currentCodes = new Set(items.map(item=>item.code));
    const merged = [...items,...previous.filter(item=>!currentCodes.has(item.code)).map(item=>({...item,balance:"0"}))];
    return merged.map(item=>{const prior=priorByCode.get(item.code);return <tr key={item.account_id ?? item.code}><td>{item.code}</td><td>{item.name_ar}</td><td>{money(item.balance)}</td><td>{money(prior?.balance ?? "0")}</td><td><button type="button" className="text-action-button" disabled={item.account_id===null || ledgerBusy} onClick={()=>void openLedger(item.account_id)}>عرض الحركة ←</button></td></tr>;});
  };
  const incomeRows = (items: {account_id:number;code:string;name_ar:string;amount:string}[], previous: IncomeStatementReport["revenues"]) => {
    const priorByCode = new Map(previous.map(item=>[item.code,item]));
    const currentCodes = new Set(items.map(item=>item.code));
    const merged = [...items,...previous.filter(item=>!currentCodes.has(item.code)).map(item=>({...item,amount:"0"}))];
    return merged.map(item=>{const prior=priorByCode.get(item.code);return <tr key={item.account_id}><td>{item.code}</td><td>{item.name_ar}</td><td>{money(item.amount)}</td><td>{money(prior?.amount ?? "0")}</td><td><button type="button" className="text-action-button" disabled={ledgerBusy} onClick={()=>void openLedger(item.account_id)}>عرض الحركة ←</button></td></tr>;});
  };
  return <div className="asset-reports">
    <div className="work-panel-head"><div><h2>{view === "balance" ? "قائمة المركز المالي" : "قائمة الدخل"}</h2><p>{view === "balance" ? "الأصول والالتزامات وحقوق الملكية في تاريخ التقرير" : "الإيرادات وتكلفة المبيعات والمصروفات وصافي نتيجة الفترة"}</p></div><div className="report-actions">{view === "balance" && <button type="button" className="subtle-button" disabled={!balance} onClick={()=>balance&&downloadCsv(`balance-sheet-${balance.as_of}.csv`,["القسم","كود الحساب","الحساب","الرصيد"],[...balance.assets.map(x=>["الأصول",x.code,x.name_ar,x.balance]),...balance.liabilities.map(x=>["الالتزامات",x.code,x.name_ar,x.balance]),...balance.equity.map(x=>["حقوق الملكية",x.code,x.name_ar,x.balance])])}>تصدير Excel / CSV</button>}<button type="button" className="subtle-button" onClick={(event)=>{const target=event.currentTarget.closest(".asset-reports");if(target){target.classList.add("print-active");window.print();target.classList.remove("print-active");}}}>طباعة / PDF</button>{view === "income" && <button type="button" className="subtle-button" disabled={!income} onClick={()=>income&&downloadCsv(`income-statement-${income.date_from}-${income.date_to}.csv`,["القسم","كود الحساب","الحساب","القيمة"],[...income.revenues.map(x=>["الإيرادات",x.code,x.name_ar,x.amount]),...income.cost_of_sales.map(x=>["تكلفة المبيعات",x.code,x.name_ar,x.amount]),...income.operating_and_other_expenses.map(x=>["المصروفات",x.code,x.name_ar,x.amount])])}>تصدير Excel / CSV</button>}<button className="primary-button" disabled={busy || !companyId} onClick={()=>void load()}>{busy?"جارٍ التحميل…":view === "balance" ? "تحديث المركز المالي" : "تحديث قائمة الدخل"}</button></div></div>
    <div className="asset-report-filters">
      {view === "income" && <label>من تاريخ<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>}
      <label>{view === "balance" ? "حتى تاريخ" : "إلى تاريخ"}<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">كل الفروع المسموح بها</option>{branches.map(item=><option key={item.id} value={item.id}>{item.name_ar} ({item.code})</option>)}</select></label>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {balance && priorBalance && income && priorIncome && <>
      {view === "balance" && <>
      <h3>قائمة المركز المالي: {balance.as_of} مقابل {priorBalance.as_of}</h3>
      <div className="asset-cashflow-totals">
        <span>إجمالي الأصول — الحالية: {money(balance.total_assets)} · السابقة: {money(priorBalance.total_assets)}</span>
        <span>إجمالي الالتزامات — الحالية: {money(balance.total_liabilities)} · السابقة: {money(priorBalance.total_liabilities)}</span>
        <span>حقوق الملكية — الحالية: {money(balance.total_equity)} · السابقة: {money(priorBalance.total_equity)}</span>
        <b>فرق الميزانية الحالية: {money(balance.difference)}</b>
      </div>
      {[["الأصول",balance.assets,priorBalance.assets],["الالتزامات",balance.liabilities,priorBalance.liabilities],["حقوق الملكية",balance.equity,priorBalance.equity]].map(([label,items,priorItems])=><div key={label as string}>
        <h3>{label as string}</h3>
        <div className="data-table-wrap"><table><thead><tr><th>كود الحساب</th><th>الحساب</th><th>السنة الحالية</th><th>السنة السابقة</th><th>التفاصيل</th></tr></thead><tbody>{rows(items as BalanceSheetReport["assets"],priorItems as BalanceSheetReport["assets"])}</tbody></table></div>
      </div>)}
      </>}
      {view === "income" && <>
      <h3>قائمة الدخل: {income.date_from} إلى {income.date_to} مقابل {priorIncome.date_from} إلى {priorIncome.date_to}</h3>
      <div className="asset-cashflow-totals">
        <span>الإيرادات — الحالية: {money(income.revenue_total)} · السابقة: {money(priorIncome.revenue_total)}</span>
        <span>تكلفة المبيعات — الحالية: {money(income.cost_of_sales_total)} · السابقة: {money(priorIncome.cost_of_sales_total)}</span>
        <span>مجمل الربح — الحالية: {money(income.gross_profit)} · السابقة: {money(priorIncome.gross_profit)}</span>
        <span>المصروفات — الحالية: {money(income.expenses_total)} · السابقة: {money(priorIncome.expenses_total)}</span>
        <b>صافي الربح — الحالية: {money(income.net_profit)} · السابقة: {money(priorIncome.net_profit)}</b>
      </div>
      {[["الإيرادات",income.revenues,priorIncome.revenues],["تكلفة المبيعات",income.cost_of_sales,priorIncome.cost_of_sales],["المصروفات التشغيلية والأخرى",income.operating_and_other_expenses,priorIncome.operating_and_other_expenses]].map(([label,items,priorItems])=><div key={label as string}>
        <h3>{label as string}</h3>
        <div className="data-table-wrap"><table><thead><tr><th>كود الحساب</th><th>الحساب</th><th>السنة الحالية</th><th>السنة السابقة</th><th>التفاصيل</th></tr></thead><tbody>{incomeRows(items as IncomeStatementReport["revenues"],priorItems as IncomeStatementReport["revenues"])}</tbody></table></div>
      </div>)}
      <p className="asset-report-note">{income.note}</p>
      </>}
      {ledgerError && <div className="error-banner">{ledgerError}</div>}
      {ledgerBusy && <div className="table-empty">جارٍ تحميل دفتر الأستاذ…</div>}
      {selectedLedger && <section className="report-drilldown">
        <div className="work-panel-head"><div><h3>دفتر الأستاذ: {selectedLedger.account_code} — {selectedLedger.account_name}</h3><p>من {selectedLedger.date_from} إلى {selectedLedger.date_to}</p></div><button type="button" className="subtle-button" onClick={()=>{setSelectedLedger(null);setSelectedJournal(null);}}>إغلاق التفاصيل</button></div>
        <div className="asset-cashflow-totals"><span>رصيد أول المدة: {money(selectedLedger.opening_balance)}</span><b>رصيد آخر المدة: {money(selectedLedger.closing_balance)}</b></div>
        <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>رقم القيد</th><th>البيان</th><th>الفرع</th><th>مدين</th><th>دائن</th><th>الرصيد</th></tr></thead><tbody>
          {selectedLedger.rows.map(line=><tr key={line.line_id}><td>{line.date}</td><td><button type="button" className="text-action-button" onClick={()=>void openJournal(line.entry_id)}>{line.entry_number}</button></td><td>{line.description}</td><td>{line.branch}</td><td>{money(line.debit)}</td><td>{money(line.credit)}</td><td>{money(line.running_balance)}</td></tr>)}
        </tbody></table>{!selectedLedger.rows.length&&<div className="table-empty">لا توجد حركات خلال الفترة المحددة.</div>}</div>
        {journalBusy && <div className="table-empty">جارٍ تحميل القيد…</div>}
        {journalError && <div className="error-banner">{journalError}</div>}
        {selectedJournal && <div className="journal-detail-inline">
          <div className="work-panel-head"><div><h3>القيد {selectedJournal.entry_number}</h3><p>{selectedJournal.entry_date} · {selectedJournal.description} · {selectedJournal.status}</p><p className="asset-report-note">أنشأ القيد: {selectedJournal.created_by_name || "غير مسجل"} · رحّل القيد: {selectedJournal.posted_by_name || (selectedJournal.status === "posted" || selectedJournal.status === "reversed" ? "غير مسجل في السجل القديم" : "لم يُرحّل بعد")}{selectedJournal.posted_at ? " · " + new Date(selectedJournal.posted_at).toLocaleString("ar-EG") : ""}{selectedJournal.reversed_by_name ? " · عكس القيد: " + selectedJournal.reversed_by_name : ""}{selectedJournal.reversed_at ? " · " + new Date(selectedJournal.reversed_at).toLocaleString("ar-EG") : ""}</p></div><button type="button" className="subtle-button" onClick={()=>setSelectedJournal(null)}>إغلاق القيد</button></div>
          <div className="data-table-wrap"><table><thead><tr><th>الحساب</th><th>البيان</th><th>مدين</th><th>دائن</th></tr></thead><tbody>
            {selectedJournal.lines.map(line=><tr key={line.id}><td>{line.account_code} — {line.account_name}</td><td>{line.description}</td><td>{money(line.debit)}</td><td>{money(line.credit)}</td></tr>)}
          </tbody></table></div>
        </div>}
      </section>}
    </>}
    {!balance && !busy && !error && <div className="table-empty">اختر الفترة ثم حدّث القوائم المالية.</div>}
  </div>;
}


// شاشة الأستاذ العام وحقوق الملكية: عرض الحركات والتغيرات المرتبطة بالحسابات.
function LedgerAndEquityPanel({ companyId, view = "ledger" }: { companyId: number | null; view?: "ledger" | "equity" }) {
  const today = localISODate();
  const [from, setFrom] = useState(new Date().getFullYear()+"-01-01");
  const [to, setTo] = useState(today);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [accountId, setAccountId] = useState("");
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [ledger, setLedger] = useState<GeneralLedgerReport|null>(null);
  const [ledgerPage, setLedgerPage] = useState(1);
  const [equity, setEquity] = useState<EquityChangesReport|null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!companyId) { setAccounts([]); setAccountId(""); return; }
    api.accounts(companyId).then(items => {
      setAccounts(items);
      setAccountId(String(items.find(item=>!item.is_group)?.id || ""));
      setLedger(null); setLedgerPage(1); setEquity(null);
    }).catch(reason => setError(reason instanceof Error ? reason.message : "تعذر تحميل الحسابات."));
    api.branches(companyId).then(items => { setBranches(items); setBranchId(""); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "تعذر تحميل الفروع."));
  }, [companyId]);
  const load = async (page = 1) => {
    if (!companyId || (view === "ledger" && !accountId)) return;
    setBusy(true); setError("");
    try {
      const [ledgerData, equityData] = await Promise.all([
        view === "ledger" ? api.generalLedger(companyId, Number(accountId), from, to, branchId ? Number(branchId) : undefined, page, 100) : Promise.resolve(null),
        view === "equity" ? api.changesInEquity(companyId, from, to, branchId ? Number(branchId) : undefined) : Promise.resolve(null),
      ]);
      if (ledgerData) { setLedger(ledgerData); setLedgerPage(page); }
      if (equityData) setEquity(equityData);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل دفتر الأستاذ والتغيرات في حقوق الملكية."); }
    finally { setBusy(false); }
  };
  const money = (value: string) => formatMoney(value);
  return <div className="asset-reports">
    <div className="work-panel-head"><div><h2>{view === "ledger" ? "دفتر الأستاذ العام" : "قائمة التغيرات في حقوق الملكية"}</h2><p>{view === "ledger" ? "كشف حركة تفصيلي للحساب مع رصيد متحرك" : "تسوية أرصدة حقوق الملكية وحركة الفترة وصافي الربح"}</p></div><div className="report-actions">{view === "ledger" && <button type="button" className="subtle-button" disabled={!ledger} onClick={()=>ledger&&downloadCsv(`general-ledger-${ledger.account_code}-${from}-${to}.csv`,["التاريخ","رقم القيد","البيان","الفرع","مدين","دائن","الرصيد"],ledger.rows.map(x=>[x.date,x.entry_number,x.description,x.branch,x.debit,x.credit,x.running_balance]))}>تصدير Excel / CSV</button>}<button type="button" className="subtle-button" onClick={(event)=>{const target=event.currentTarget.closest(".asset-reports");if(target){target.classList.add("print-active");window.print();target.classList.remove("print-active");}}}>طباعة / PDF</button>{view === "equity" && <button type="button" className="subtle-button" disabled={!equity} onClick={()=>equity&&downloadCsv(`equity-changes-${from}-${to}.csv`,["كود الحساب","الحساب","رصيد أول المدة","حركة الفترة","الرصيد قبل الربح"],equity.accounts.map(x=>[x.code,x.name_ar,x.opening_balance,x.period_movement,x.closing_balance_before_profit]))}>تصدير Excel / CSV</button>}<button className="primary-button" disabled={busy || !companyId || (view === "ledger" && !accountId)} onClick={()=>void load()}>{busy?"جارٍ التحميل…":view === "ledger" ? "عرض دفتر الأستاذ" : "عرض حقوق الملكية"}</button></div></div>
    <div className="asset-report-filters">
      {view === "ledger" && <label>الحساب<select value={accountId} onChange={e=>setAccountId(e.target.value)}><option value="">اختر الحساب</option>{accounts.filter(item=>!item.is_group).map(item=><option key={item.id} value={item.id}>{item.code} — {item.name_ar}</option>)}</select></label>}
      <label>من تاريخ<input type="date" value={from} onChange={e=>setFrom(e.target.value)}/></label>
      <label>إلى تاريخ<input type="date" value={to} onChange={e=>setTo(e.target.value)}/></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">كل الفروع المسموح بها</option>{branches.map(item=><option key={item.id} value={item.id}>{item.name_ar} ({item.code})</option>)}</select></label>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {view === "ledger" && ledger && <>
      <h3>دفتر الأستاذ: {ledger.account_code} — {ledger.account_name}</h3>
      <div className="asset-cashflow-totals"><span>رصيد أول المدة: {money(ledger.opening_balance)}</span><b>رصيد آخر المدة: {money(ledger.closing_balance)}</b></div>
      <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>رقم القيد</th><th>البيان</th><th>الفرع</th><th>مدين</th><th>دائن</th><th>الرصيد المتحرك</th></tr></thead><tbody>
        {ledger.rows.map(row=><tr key={row.line_id}><td>{row.date}</td><td>{row.entry_number}</td><td>{row.description}</td><td>{row.branch}</td><td>{money(row.debit)}</td><td>{money(row.credit)}</td><td>{money(row.running_balance)}</td></tr>)}
      </tbody></table>{!ledger.rows.length&&<div className="table-empty">لا توجد حركات على الحساب خلال الفترة.</div>}</div>
      <div className="asset-cashflow-totals">
        <span>صفحة {ledger.pagination.page} من {ledger.pagination.total_pages} — إجمالي الحركات: {ledger.pagination.total_rows.toLocaleString("ar-EG")}</span>
        <div className="report-actions">
          <button type="button" className="subtle-button" disabled={busy || !ledger.pagination.has_previous} onClick={()=>void load(ledgerPage-1)}>السابق</button>
          <button type="button" className="subtle-button" disabled={busy || !ledger.pagination.has_next} onClick={()=>void load(ledgerPage+1)}>التالي</button>
        </div>
      </div>
    </>}
    {view === "equity" && equity && <>
      <h3>قائمة التغيرات في حقوق الملكية</h3>
      <div className="asset-cashflow-totals"><span>حقوق الملكية أول المدة: {money(equity.opening_equity)}</span><span>حركة الحسابات: {money(equity.equity_movements)}</span><span>صافي ربح الفترة: {money(equity.period_net_profit)}</span><b>حقوق الملكية آخر المدة: {money(equity.closing_equity)}</b></div>
      <div className="data-table-wrap"><table><thead><tr><th>الحساب</th><th>أول المدة</th><th>الحركة</th><th>آخر المدة قبل الربح</th></tr></thead><tbody>
        {equity.accounts.map(row=><tr key={row.account_id}><td>{row.code} — {row.name_ar}</td><td>{money(row.opening_balance)}</td><td>{money(row.period_movement)}</td><td>{money(row.closing_balance_before_profit)}</td></tr>)}
      </tbody></table></div>
      <p className="asset-report-note">{equity.note}</p>
    </>}
  </div>;
}

// التطبيق الرئيسي: إدارة حالة الجلسة والشركة والفرع والتنقل وعمليات القيود.
export default function App() {
  const [authStatus, setAuthStatus] = useState<"checking" | "signed-out" | "signed-in">("checking");
  const [authRefresh, setAuthRefresh] = useState(0);
  const [currentUser, setCurrentUser] = useState<SessionUser | null>(null);
  const [isPlatformOwner, setIsPlatformOwner] = useState(false);
  const [themePreference, setThemePreference] = useState<ThemePreference>("system");
  const [themeSaving, setThemeSaving] = useState(false);
  const themeSavingRef = useRef(false);
  const [systemPrefersDark, setSystemPrefersDark] = useState(() => window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false);
  const effectiveTheme = themePreference === "system" ? (systemPrefersDark ? "dark" : "light") : themePreference;
  const [active, setActive] = useState<Section>("overview");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [openNavGroups, setOpenNavGroups] = useState<string[]>(["الرئيسية", "المحاسبة", "القوائم المالية"]);

  // Keep the mobile drawer modal to touch and keyboard users while it is open.
  useEffect(() => {
    if (!sidebarOpen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSidebarOpen(false);
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [sidebarOpen]);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyId, setCompanyId] = useState<number | null>(null);
  const [membershipRole, setMembershipRole] = useState<CompanyMembership["role"] | null>(null);
  const [membershipModuleDenials, setMembershipModuleDenials] = useState<Record<string, string[]>>({});
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [costCenters, setCostCenters] = useState<CostCenter[]>([]);
  const [journals, setJournals] = useState<Journal[]>([]);
  const [journalSummary, setJournalSummary] = useState({ total: 0, drafts: 0, posted: 0 });
  const [journalPage, setJournalPage] = useState(1);
  const [journalCursor, setJournalCursor] = useState<string | null>(null);
  const [journalNextCursor, setJournalNextCursor] = useState<string | null>(null);
  const [journalPreviousCursor, setJournalPreviousCursor] = useState<string | null>(null);
  const [journalCount, setJournalCount] = useState(0);
  const [journalLoading, setJournalLoading] = useState(false);
  const [trialBalance, setTrialBalance] = useState<TrialBalance | null>(null);
  const [trialBalanceFrom, setTrialBalanceFrom] = useState(new Date().getFullYear()+"-01-01");
  const [trialBalanceTo, setTrialBalanceTo] = useState(localISODate());
  const [trialBalanceSearch, setTrialBalanceSearch] = useState("");
  const [excludeClosingEntries, setExcludeClosingEntries] = useState(false);
  const [customerAging, setCustomerAging] = useState<CustomerAging | null>(null);
  const [supplierAging, setSupplierAging] = useState<SupplierAging | null>(null);
  const [agingLoading, setAgingLoading] = useState(false);
  const [agingError, setAgingError] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [journalModal, setJournalModal] = useState(false);
  const [reviewingJournal, setReviewingJournal] = useState(false);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [fiscalYears, setFiscalYears] = useState<FiscalYear[]>([]);
  const [saving, setSaving] = useState(false);
  const [postingId, setPostingId] = useState<number | null>(null);
  const [reversingId, setReversingId] = useState<number | null>(null);
  const [selectedJournal, setSelectedJournal] = useState<Journal | null>(null);
  const [journalError, setJournalError] = useState("");
  const [draft, setDraft] = useState({ branch: "", fiscal_year: "", entry_number: "", entry_date: localISODate(), description: "", source_type: "manual" as "manual" | "opening" | "closing" });
  const [journalLines, setJournalLines] = useState<DraftLine[]>([{ account: "", debit: "", credit: "", description: "", cost_center: "" }, { account: "", debit: "", credit: "", description: "", cost_center: "" }]);
  const visibleNavigation = useMemo(() => {
    let roleNavigation = navigation;
    if (membershipRole === "warehouse_clerk") {
      roleNavigation = navigation.filter((item) => item.id === "inventory" || item.id === "about" || item.id === "my-account");
    } else if (membershipRole === "internal_auditor") {
      roleNavigation = navigation.filter((item) => !["hr", "setup", "backup", "approvals", "access"].includes(item.id) || item.id === "my-account");
    } else if (membershipRole === "purchasing_manager" || membershipRole === "purchasing_officer") {
      roleNavigation = navigation.filter((item) => ["purchasing", "suppliers", "inventory", "about", "my-account"].includes(item.id));
    } else if (membershipRole === "sales_manager" || membershipRole === "sales_officer") {
      roleNavigation = navigation.filter((item) => ["sales-workflow", "customers", "inventory", "about", "my-account"].includes(item.id));
    } else if (membershipRole === "warehouse_manager") {
      roleNavigation = navigation.filter((item) => ["inventory", "about", "my-account"].includes(item.id));
    } else if (isHrOnlyRole(membershipRole)) {
      const canReviewHrAudit = membershipRole === "hr_manager" || membershipRole === "hr_auditor";
      roleNavigation = navigation.filter((item) =>
        item.id === "hr" || item.id === "about" || item.id === "my-account" || (canReviewHrAudit && item.id === "audit")
      );
    }
    const sectionModules: Partial<Record<Section, string>> = {
      journals: "accounting", accounts: "accounting", "cost-centers": "accounting",
      "fiscal-years": "accounting", accruals: "accounting",
      customers: "customers", "sales-workflow": "sales", suppliers: "suppliers",
      purchasing: "purchasing", inventory: "inventory", treasury: "treasury",
      "fixed-assets": "fixed_assets", hr: "hr", "trial-balance": "reports",
      "balance-sheet": "reports", "income-statement": "reports", "general-ledger": "reports",
      "equity-changes": "reports", "cash-flow-activity": "reports", "cash-flow-direct": "reports",
      "cash-flow-indirect": "reports", "expense-analysis": "reports", "party-statements": "reports",
      "operational-reconciliation": "reports", tax: "tax",
      approvals: "approvals", setup: "setup",
    };
    return roleNavigation.filter((item) => {
      const module = sectionModules[item.id];
      const moduleVisible = !module || !(membershipModuleDenials[module] || []).includes("view");
      const screenVisible = !(membershipModuleDenials[`screen:${item.id}`] || []).includes("view");
      return moduleVisible && screenVisible;
    });
  }, [membershipRole, membershipModuleDenials]);
  const current = useMemo(() => visibleNavigation.find((item) => item.id === active), [active, visibleNavigation]);

  useEffect(() => {
    if (membershipRole && visibleNavigation.length && !visibleNavigation.some((item) => item.id === active)) {
      setActive(visibleNavigation[0].id);
    }
  }, [active, membershipRole, visibleNavigation]);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setSystemPrefersDark(media.matches);
    update();
    media.addEventListener?.("change", update);
    return () => media.removeEventListener?.("change", update);
  }, []);

  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-theme", effectiveTheme);
    root.style.colorScheme = effectiveTheme;
    document.body?.setAttribute("data-theme", effectiveTheme);
    document.getElementById("root")?.setAttribute("data-theme", effectiveTheme);
  }, [effectiveTheme]);

  useEffect(() => {
    let cancelled = false;
    setAuthStatus("checking");
    authApi.current().then(async (session) => {
      if (cancelled) return;
      if (!session.authenticated) {
        setCurrentUser(null);
        setAuthStatus("signed-out");
        return;
      }
      setCurrentUser(session.user || null);
      setIsPlatformOwner(Boolean(session.user?.is_platform_owner));
      setThemePreference(session.user?.theme_preference || "system");
      setAuthStatus("signed-in");
      try {
        const items = await api.companies();
        if (cancelled) return;
        setCompanies(items);
        if (items.length && !session.user?.is_platform_owner) setCompanyId(items[0].id);
        else if (!session.user?.is_platform_owner) setActive("setup");
      } catch (reason) {
        if (cancelled) return;
        const failure = reason as Error & { status?: number };
        setError(failure.message);
        // رفض الصلاحية لا ينهي الجلسة؛ أما 401 فيعني أن الجلسة غير صالحة.
        setAuthStatus(failure.status === 401 ? "signed-out" : "signed-in");
      }
    }).catch((reason: Error) => {
      if (cancelled) return;
      setError(reason.message);
      setAuthStatus("signed-out");
    });
    return () => { cancelled = true; };
  }, [authRefresh]);

  useEffect(() => {
    if (!companyId) { setMembershipRole(null); setMembershipModuleDenials({}); return; }
    let cancelled = false;
    setMembershipRole(null);
    setMembershipModuleDenials({});
    api.currentMembership(companyId).then((membership) => {
      if (cancelled) return;
      setMembershipRole(membership.role);
      setMembershipModuleDenials(membership.module_denials || {});
      if (membership.role === "warehouse_clerk" || membership.role === "warehouse_manager") setActive("inventory");
      else if (membership.role === "purchasing_manager" || membership.role === "purchasing_officer") setActive("purchasing");
      else if (membership.role === "sales_manager" || membership.role === "sales_officer") setActive("sales-workflow");
      else if (isHrOnlyRole(membership.role)) setActive("hr");
    }).catch((reason: Error) => {
      if (!cancelled) setError(reason.message || "تعذر تحميل صلاحيات المستخدم.");
    });
    return () => { cancelled = true; };
  }, [companyId]);

  useEffect(() => {
    if (!companyId || !membershipRole || isOperationalOnlyRole(membershipRole) || isHrOnlyRole(membershipRole)) {
      if (isOperationalOnlyRole(membershipRole) || isHrOnlyRole(membershipRole)) { setAccounts([]); setCostCenters([]); }
      return;
    }
    setJournalPage(1);
    setJournalCursor(null);
    setJournalNextCursor(null);
    setJournalPreviousCursor(null);
    setSearch("");
    let cancelled = false;
    setLoading(true);
    setError("");
    Promise.all([api.accounts(companyId), api.costCenters(companyId), api.journalSummary(companyId)])
      .then(([accountItems, costCenterItems, summary]) => {
        if (!cancelled) { setAccounts(accountItems); setCostCenters(costCenterItems); setJournalSummary(summary); }
      })
      .catch((reason: Error) => { if (!cancelled) setError(reason.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [companyId, membershipRole]);

  useEffect(() => {
    if (!companyId || !membershipRole || isOperationalOnlyRole(membershipRole) || isHrOnlyRole(membershipRole)) {
      setJournals([]); setJournalCount(0); setJournalNextCursor(null); setJournalPreviousCursor(null); return;
    }
    let cancelled = false;
    setJournalLoading(true);
    api.journals(companyId, journalCursor, search).then((page) => {
      if (!cancelled) {
        setJournals(page.results);
        setJournalCount(page.results.length);
        setJournalNextCursor(cursorFromPageLink(page.next));
        setJournalPreviousCursor(cursorFromPageLink(page.previous));
      }
    }).catch((reason: Error) => {
      if (!cancelled) setJournalError(reason.message);
    }).finally(() => { if (!cancelled) setJournalLoading(false); });
    return () => { cancelled = true; };
  }, [companyId, journalCursor, search, membershipRole]);

  useEffect(() => {
    if (!companyId) { setBranches([]); setFiscalYears([]); return; }
    Promise.all([api.branches(companyId), api.fiscalYears(companyId)]).then(([branchRows, yearRows]) => {
      setBranches(branchRows.filter((row) => row.is_active && row.company === companyId)); setFiscalYears(yearRows.filter((row) => row.company === companyId));
      setDraft((old) => ({ ...old, branch: String(branchRows.find((row) => row.is_active && row.company === companyId)?.id || ""), fiscal_year: String(yearRows.find((row) => row.company === companyId && row.status === "open")?.id || "") }));
    }).catch((reason: Error) => setJournalError(reason.message));
  }, [companyId]);

  useEffect(() => {
    if (active !== "overview" || !companyId || !membershipRole || membershipRole === "warehouse_clerk" || isHrOnlyRole(membershipRole)) return;
    let cancelled = false;
    setAgingLoading(true); setAgingError("");
    Promise.all([
      salesApi.customerAging(companyId),
      purchasingApi.supplierAging(companyId),
    ]).then(([customers, suppliers]) => {
      if (!cancelled) { setCustomerAging(customers); setSupplierAging(suppliers); }
    }).catch((reason: Error) => {
      if (!cancelled) setAgingError(reason.message || "تعذر تحميل أرصدة العملاء والموردين.");
    }).finally(() => { if (!cancelled) setAgingLoading(false); });
    return () => { cancelled = true; };
  }, [active, companyId, membershipRole]);

  const debitTotal = journalLines.reduce((sum, line) => sum + (Number(line.debit) || 0), 0);
  const creditTotal = journalLines.reduce((sum, line) => sum + (Number(line.credit) || 0), 0);
  const journalDifference = debitTotal - creditTotal;
  // التحقق من اكتمال مسودة القيد وتوازن أطرافه قبل السماح بالحفظ أو الترحيل.
const validateDraft = () => {
    setJournalError("");
    if (!companyId || !draft.branch || !draft.fiscal_year) { setJournalError("حدد الشركة والفرع والسنة المالية."); return; }
    if (!draft.entry_number.trim() || !draft.description.trim()) { setJournalError("أدخل رقم القيد والبيان العام قبل المراجعة."); return; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(draft.entry_date) || Number.isNaN(Date.parse(draft.entry_date))) { setJournalError("أدخل تاريخاً صحيحاً للقيد."); return; }
    const selectedYear = fiscalYears.find((year) => year.id === Number(draft.fiscal_year));
    if (!selectedYear || selectedYear.status !== "open") { setJournalError("لا يمكن تسجيل القيد إلا في سنة مالية مفتوحة."); return; }
    if (draft.entry_date < selectedYear.start_date || draft.entry_date > selectedYear.end_date) { setJournalError("تاريخ القيد خارج حدود السنة المالية المحددة."); return; }
    if (journalLines.length < 2) { setJournalError("يجب أن يحتوي القيد على سطرين على الأقل."); return; }
    const invalidLine = journalLines.some((line) => {
      const debit = Number(line.debit || 0);
      const credit = Number(line.credit || 0);
      return !line.account || !Number.isFinite(debit) || !Number.isFinite(credit) || debit < 0 || credit < 0 ||
        (debit > 0 && credit > 0) || (debit === 0 && credit === 0);
    });
    if (invalidLine) { setJournalError("راجع السطور: اختر حساباً صالحاً وأدخل مبلغاً موجباً في المدين أو الدائن فقط."); return; }
    if (Math.abs(journalDifference) > 0.00005) { setJournalError("القيد غير متوازن. يجب أن يتساوى إجمالي المدين والدائن."); return; }
    return true;
  };
  // حفظ القيد كمسودة عبر واجهة الخادم ثم تحديث بيانات الشاشة.
const saveDraft = async () => {
    if (!validateDraft()) return;
    const targetCompanyId = companyId;
    if (targetCompanyId === null) return;
    setSaving(true);
    try {
      await api.createJournal({ company: companyId, branch: Number(draft.branch), fiscal_year: Number(draft.fiscal_year), entry_number: draft.entry_number, entry_date: draft.entry_date, description: draft.description, source_type: draft.source_type, lines: journalLines.map((line) => ({ account: Number(line.account), debit: line.debit || "0", credit: line.credit || "0", description: line.description || draft.description, cost_center: line.cost_center ? Number(line.cost_center) : null })) });
      const [page, summary] = await Promise.all([api.journals(targetCompanyId, null, search), api.journalSummary(targetCompanyId)]);
      setJournals(page.results); setJournalCount(page.results.length); setJournalNextCursor(cursorFromPageLink(page.next)); setJournalPreviousCursor(cursorFromPageLink(page.previous)); setJournalSummary(summary); setJournalPage(1);
      setJournalModal(false); setReviewingJournal(false);
      setDraft((old) => ({ ...old, entry_number: "", description: "", source_type: "manual" }));
      setJournalLines([{ account: "", debit: "", credit: "", description: "", cost_center: "" }, { account: "", debit: "", credit: "", description: "", cost_center: "" }]);
    } catch (reason) { setJournalError(reason instanceof Error ? reason.message : "تعذر حفظ القيد."); }
    finally { setSaving(false); }
  };
  // طلب ترحيل القيد المحدد وتحديث قائمة القيود بعد استجابة الخادم.
const postDraft = async (entry: Journal) => {
    if (!window.confirm("تأكيد ترحيل القيد " + entry.entry_number + "؟ لن يمكن تعديله بعد الترحيل.")) return;
    setJournalError(""); setPostingId(entry.id);
    try { await api.postJournal(entry.id); setSelectedJournal(null); if (companyId) { const page = await api.journals(companyId, journalCursor, search); setJournals(page.results); setJournalCount(page.results.length); setJournalNextCursor(cursorFromPageLink(page.next)); setJournalPreviousCursor(cursorFromPageLink(page.previous)); setJournalSummary(await api.journalSummary(companyId)); } }
    catch (reason) { setJournalError(reason instanceof Error ? reason.message : "تعذر ترحيل القيد."); }
    finally { setPostingId(null); }
  };
  // عكس قيد مرحّل بعد التأكيد، ثم تحديث قائمة القيود وإظهار نتيجة العملية.
  const reverseJournal = async (entry: Journal) => {
    if (!window.confirm("سيتم إنشاء قيد عكسي وترحيله وربطه بالقيد " + entry.entry_number + ". هل تريد المتابعة؟")) return;
    setJournalError(""); setReversingId(entry.id);
    try {
      await api.reverseJournal(entry.id);
      if (companyId) { const page = await api.journals(companyId, journalCursor, search); setJournals(page.results); setJournalCount(page.results.length); setJournalNextCursor(cursorFromPageLink(page.next)); setJournalPreviousCursor(cursorFromPageLink(page.previous)); setJournalSummary(await api.journalSummary(companyId)); }
      if (selectedJournal?.id === entry.id) setSelectedJournal(null);
    } catch (reason) {
      setJournalError(reason instanceof Error ? reason.message : "تعذر عكس القيد.");
    } finally {
      setReversingId(null);
    }
  };
  const filteredJournals = journals;
  const selectedCompany = companies.find((company) => company.id === companyId);
  const currentEmployeeProfile = currentUser?.employee_profiles.find((profile) => profile.company_id === companyId);
  const today = new Intl.DateTimeFormat("ar-EG", { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(new Date());

  useEffect(() => {
    if (active !== "trial-balance" || !companyId) return;
    let cancelled = false;
    setLoading(true);
    api.trialBalance(companyId, trialBalanceFrom, trialBalanceTo, excludeClosingEntries).then((result) => { if (!cancelled) setTrialBalance(result); })
      .catch((reason: Error) => { if (!cancelled) setError(reason.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [active, companyId, trialBalanceFrom, trialBalanceTo, excludeClosingEntries]);

  const changeThemePreference = async (next: ThemePreference) => {
    if (themeSavingRef.current || next === themePreference) return;
    const previous = themePreference;
    themeSavingRef.current = true;
    setThemeSaving(true);
    setThemePreference(next);
    try {
      await authApi.updateThemePreference(next);
      setCurrentUser(current => current ? { ...current, theme_preference: next } : current);
    } catch (reason) {
      setThemePreference(previous);
      setError(reason instanceof Error ? reason.message : "تعذر حفظ تفضيل المظهر.");
    } finally {
      themeSavingRef.current = false;
      setThemeSaving(false);
    }
  };

  const logoutCurrentUser = async () => {
    try {
      await authApi.logout();
      setAuthStatus("signed-out");
      setCurrentUser(null);
      setIsPlatformOwner(false);
      setCompanies([]); setCompanyId(null); setAccounts([]); setJournals([]);
      setSelectedJournal(null); setSidebarOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تسجيل الخروج.");
    }
  };

  if (authStatus === "checking") {
    return <main className="auth-screen" dir="rtl"><div className="auth-card"><div className="table-empty">جارٍ التحقق من جلسة الدخول…</div></div></main>;
  }
  if (authStatus === "signed-out") {
    return <LoginPanel onLogin={() => setAuthRefresh((value) => value + 1)} />;
  }
  if (isPlatformOwner) {
    return <OwnerPortalPanel companies={companies} onCompaniesChanged={setCompanies} onLogout={logoutCurrentUser} themePreference={themePreference} onThemePreferenceChange={changeThemePreference} themeSaving={themeSaving} effectiveTheme={effectiveTheme} />;;
  }

  return (
    <div className={`app-shell ${sidebarCollapsed ? "sidebar-collapsed" : ""}`} dir="rtl" data-theme={effectiveTheme}>
      {sidebarOpen && <button className="mobile-scrim" aria-label="إغلاق القائمة" onClick={() => setSidebarOpen(false)} />}
      <aside id="app-sidebar" className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`} aria-label="القائمة الرئيسية">
        <div className="brand-lockup"><div className="brand-symbol">A</div><div><strong>ADMRAIL</strong><span>ENTERPRISE PLATFORM</span></div>
          <button className="sidebar-collapse-toggle" type="button" onClick={() => setSidebarCollapsed(value => !value)} aria-label={sidebarCollapsed ? "توسيع القائمة" : "طي القائمة"} title={sidebarCollapsed ? "توسيع القائمة" : "طي القائمة"}>{sidebarCollapsed ? "⟨" : "⟩"}</button><button className="sidebar-close" onClick={() => setSidebarOpen(false)} aria-label="إغلاق القائمة">×</button></div>
        <div className="workspace"><div className="workspace-avatar">AE</div><div><strong>مساحة العمل</strong><small>{selectedCompany?.name_ar || "اختر الشركة"}</small></div>
          <select aria-label="الشركة" value={companyId ?? ""} onChange={(event) => setCompanyId(Number(event.target.value) || null)}>
            <option value="">—</option>{companies.map((company) => <option key={company.id} value={company.id}>{company.name_ar}</option>)}
          </select></div>
        <nav className="navigation" aria-label="أقسام النظام">
          {["الرئيسية", "المحاسبة", "المبيعات", "المشتريات", "المخزون", "المالية", "الموارد البشرية", "القوائم المالية", "تقارير أخرى", "التقارير", "الإدارة"].filter((group) => visibleNavigation.some((item) => item.group === group)).map((group) => {
            const groupItems = visibleNavigation.filter((item) => item.group === group);
            const expanded = openNavGroups.includes(group);
            const containsActive = groupItems.some((item) => item.id === active);
            return <div className={`nav-group ${expanded ? "nav-group-open" : ""}`} key={group}>
              <button type="button" className={`nav-group-toggle ${containsActive ? "nav-group-active" : ""}`}
                aria-expanded={expanded}
                onClick={() => setOpenNavGroups(current => current.includes(group) ? current.filter(item => item !== group) : [...current, group])}>
                <span className="nav-group-label">{group}</span><span className="nav-group-short" aria-hidden="true">{group.slice(0, 1)}</span><span className="nav-group-chevron" aria-hidden="true">{expanded ? "⌃" : "⌄"}</span>
              </button>
              {expanded && <div className="nav-group-items">
                {groupItems.map((item) => <button key={item.id} className={`nav-item ${active === item.id ? "nav-active" : ""}`} title={item.label} aria-label={item.label}
                  onClick={() => { setActive(item.id); setSearch(""); setJournalPage(1); setJournalCursor(null); setSidebarOpen(false); }}>
                  <span className="nav-icon"><AdmIcon name={item.icon as AdmIconName} size={18} /></span><span>{item.label}</span>{active === item.id && <i />}
                </button>)}
              </div>}
            </div>;
          })}
        </nav>
        <div className="sidebar-bottom"><a className="admin-link" href="/admin/" target="_blank" rel="noreferrer">فتح لوحة إدارة النظام ↗</a>
          <div className="user-profile"><div className="user-avatar">{(currentEmployeeProfile?.full_name_ar || currentUser?.display_name || "م").slice(0, 1)}</div><div><strong>{currentEmployeeProfile?.full_name_ar || currentUser?.display_name || "مستخدم النظام"}</strong><small>{currentEmployeeProfile ? `رقم وظيفي: ${currentEmployeeProfile.code}` : currentUser?.username || "حساب النظام"}</small></div><span>•••</span></div></div>
      </aside>
      <main className="main-area">
        <header className="topbar"><div className="topbar-start"><button className="menu-toggle" type="button" onClick={() => setSidebarOpen(true)} aria-label="فتح القائمة" aria-expanded={sidebarOpen} aria-controls="app-sidebar">☰</button>
          <div className="breadcrumb"><span>Admrail ERP v2</span><b>/</b>{current?.label}</div></div>
          <div className="topbar-actions"><div className="period-select"><span className="period-dot" /> {selectedCompany?.name_ar || "لا توجد شركة"} <span>⌄</span></div>
            <div className="user-identity" title={currentUser?.username || ""}><strong>{currentEmployeeProfile?.full_name_ar || currentUser?.display_name || currentUser?.username || "مستخدم النظام"}</strong><small>{currentEmployeeProfile?.branch__name_ar || currentUser?.username || ""}</small></div>
            <label className="theme-preference" aria-label="مظهر الواجهة"><span>المظهر</span><select className="theme-select" value={themePreference} disabled={themeSaving} aria-busy={themeSaving} onChange={event => void changeThemePreference(event.target.value as ThemePreference)}><option value="light">عادي</option><option value="dark">داكن</option><option value="system">حسب الجهاز</option></select></label>
            <button className="icon-button" aria-label="البحث" onClick={() => document.getElementById("global-search")?.focus()}>⌕</button>
            <a className="admin-shortcut" href="/admin/" target="_blank" rel="noreferrer">الإدارة</a>
            <button type="button" className="subtle-button" onClick={() => void logoutCurrentUser()}>تسجيل الخروج</button></div></header>
        <div className="page-content">
          <section className="welcome-row"><div><p className="eyebrow">{today} · Admrail ERP v2</p><h1>{active === "overview" ? "أهلاً بك في Admrail ERP v2" : current?.label}</h1>
            <p className="welcome-copy">{active === "overview" ? "نظرة موحدة على أعمال شركتك وبياناتها." : "بيانات مباشرة من خدمات النظام المحاسبية."}</p></div>
            {companyId !== null && membershipRole !== null && !isOperationalOnlyRole(membershipRole) && membershipRole !== "internal_auditor" && !isHrOnlyRole(membershipRole) && active !== "customers" && active !== "suppliers" && active !== "purchasing" && active !== "inventory" && <button className="primary-button" onClick={() => { setActive("journals"); setReviewingJournal(false); setJournalLines([{ account: "", debit: "", credit: "", description: "", cost_center: "" }, { account: "", debit: "", credit: "", description: "", cost_center: "" }]); setJournalModal(true); setJournalError(""); }}><span>＋</span> قيد جديد</button>}</section>

          {error && <div className="error-banner"><strong>تعذر تحميل البيانات</strong><span>{error}</span></div>}
          {active === "overview" && <Suspense fallback={panelFallback}><DashboardPanel key={companyId ?? "none"} companyId={companyId} currency={selectedCompany?.base_currency_code || ""} branches={branches} onNavigate={(section) => { if (visibleNavigation.some((item) => item.id === section)) setActive(section); }} /></Suspense>}
          {active === "overview" && <>
            <div className="section-heading"><div><h2>ملخص البيانات</h2><p>الأرقام التالية مبنية على السجلات المحملة من قاعدة البيانات</p></div><span className="module-count">{loading ? "جارٍ التحديث…" : "تحديث مباشر"}</span></div>
            <div className="metrics-grid">
              {[
                { label: "عدد الحسابات", value: accounts.length.toLocaleString("ar-EG"), note: "دليل الحسابات للشركة", icon: "accounts", tone: "blue" },
                { label: "إجمالي قيود اليومية", value: journalSummary.total.toLocaleString("ar-EG"), note: "إجمالي سجلات الشركة", icon: "journal", tone: "orange" },
                { label: "القيود المرحلة", value: journalSummary.posted.toLocaleString("ar-EG"), note: "قيود معتمدة محاسبياً", icon: "approvals", tone: "green" },
                { label: "القيود المسودة", value: journalSummary.drafts.toLocaleString("ar-EG"), note: "تحتاج إلى مراجعة وترحيل", icon: "calendar", tone: "purple" },
              ].map((metric) => <article className="metric-card" key={metric.label}><div className="metric-top"><span>{metric.label}</span><i className={`metric-icon ${metric.tone}`}>{metric.icon}</i></div>
                <strong className="metric-value">{loading ? "…" : metric.value}</strong><small>{metric.note}</small></article>)}
            </div>
            <div className="section-heading module-heading"><div><h2>موقف الذمم المدينة والدائنة</h2><p>أرصدة الفواتير المرحلة حتى تاريخ اليوم، مع تفاصيل أعمار الاستحقاق</p></div><span className="module-count">{agingLoading ? "جارٍ التحديث…" : customerAging && supplierAging ? "محدث" : "—"}</span></div>
            {agingError && <div className="error-banner">{agingError}</div>}
            <div className="metrics-grid receivables-payables-grid">
              <button type="button" className="metric-card aging-metric-card" onClick={() => setActive("sales-workflow")}>
                <div className="metric-top"><span>مديونية العملاء</span><i className="metric-icon violet">↗</i></div>
                <strong className="metric-value">{agingLoading ? "…" : formatMoney(customerAging?.totals.total_due || "0")}</strong>
                <small>اضغط لفتح تقرير أعمار مديونية العملاء</small>
                <div className="aging-buckets"><span>غير مستحق {formatMoney(customerAging?.totals.not_due || "0")}</span><span>متأخر {formatMoney(sumDecimalToFixed([String(customerAging?.totals.total_due || 0), "-" + String(customerAging?.totals.not_due || 0)], 4))}</span></div>
              </button>
              <button type="button" className="metric-card aging-metric-card" onClick={() => setActive("purchasing")}>
                <div className="metric-top"><span>مستحقات الموردين</span><i className="metric-icon orange">↙</i></div>
                <strong className="metric-value">{agingLoading ? "…" : formatMoney(supplierAging?.totals.total_due || "0")}</strong>
                <small>اضغط لفتح تقرير أعمار مديونية الموردين</small>
                <div className="aging-buckets"><span>غير مستحق {formatMoney(supplierAging?.totals.not_due || "0")}</span><span>متأخر {formatMoney(sumDecimalToFixed([String(supplierAging?.totals.total_due || 0), "-" + String(supplierAging?.totals.not_due || 0)], 4))}</span></div>
              </button>
            </div>
            <div className="section-heading module-heading"><div><h2>وحدات النظام</h2><p>البنية الأساسية للوحدات الرئيسية</p></div><span className="module-count">7 وحدات أساسية</span></div>
            <div className="modules-grid">{modules.filter((module) => visibleNavigation.some((item) => item.id === module.section)).map((module) => <button className="module-card" key={module.title} onClick={() => setActive(module.section)}>
              <i className={`module-icon ${module.tone}`}><AdmIcon name={module.icon as AdmIconName} size={20} /></i><div><strong>{module.title}</strong><small>{module.detail}</small></div><span className="module-arrow">←</span></button>)}</div>
            <section className="activity-panel"><div className="activity-title"><div><h2>أحدث قيود اليومية</h2><p>آخر خمس حركات مسجلة</p></div><button className="subtle-button" onClick={() => setActive("journals")}>عرض الكل ←</button></div>
              {journals.slice(0, 5).length ? <div className="data-table-wrap"><table><thead><tr><th>رقم القيد</th><th>التاريخ</th><th>البيان</th><th>الحالة</th></tr></thead><tbody>{journals.slice(0, 5).map((entry) => <tr key={entry.id}><td>{entry.entry_number}</td><td>{entry.entry_date}</td><td>{entry.description}</td><td><span className={`status-pill ${entry.status}`}>{statusNames[entry.status] || entry.status}</span></td></tr>)}</tbody></table></div>
                : <div className="empty-state"><div className="empty-graphic">◷</div><strong>{loading ? "جارٍ تحميل القيود" : "لا توجد قيود حتى الآن"}</strong><p>ستظهر القيود هنا بمجرد تسجيلها في الشركة المختارة.</p></div>}</section>
          </>}

          {active === "cost-centers" && <Suspense fallback={panelFallback}><CostCentersPanel companyId={companyId} /></Suspense>}
          {active === "fiscal-years" && <Suspense fallback={panelFallback}><FiscalYearsPanel companyId={companyId} onStructureChanged={async () => { if (!companyId) return; const rows = await api.fiscalYears(companyId); setFiscalYears(rows.filter(row => row.company === companyId)); setDraft(old => ({ ...old, fiscal_year: rows.find(row => row.status === "open")?.id ? String(rows.find(row => row.status === "open")!.id) : "" })); }} /></Suspense>}
          {active === "accruals" && <Suspense fallback={panelFallback}><AccrualsPanel companyId={companyId} /></Suspense>}
          {active === "accounts" && <Suspense fallback={panelFallback}><AccountsPanel companyId={companyId} companyName={selectedCompany?.name_ar || "الشركة"} activity={selectedCompany?.activity} activityAssignments={selectedCompany?.activity_assignments} accounts={accounts} onRefresh={async () => { if (!companyId) return; const rows = await api.accounts(companyId); setAccounts(rows); }} /></Suspense>}

          {active === "journals" && <section className="work-panel journal-register-panel"><div className="work-panel-head"><div><h2>قيود اليومية</h2><p>سجل القيود وحالات الترحيل للشركة المحددة</p></div><button className="primary-button" onClick={() => { setReviewingJournal(false); setDraft(old => ({ ...old, source_type: "manual" })); setJournalLines([{ account: "", debit: "", credit: "", description: "", cost_center: "" }, { account: "", debit: "", credit: "", description: "", cost_center: "" }]); setJournalModal(true); setJournalError(""); }}>＋ قيد جديد</button></div>
            {journalError && <div className="error-banner">{journalError}</div>}<div className="table-toolbar"><input id="global-search" value={search} onChange={(event) => { setSearch(event.target.value); setJournalPage(1); setJournalCursor(null); }} placeholder="ابحث برقم القيد أو البيان…" /><span className="module-count">{journalLoading ? "جارٍ التحميل…" : `${journalCount.toLocaleString("ar-EG")} قيد في الصفحة`}</span></div>
            <div className="data-table-wrap"><table><thead><tr><th>رقم القيد</th><th>التاريخ</th><th>البيان</th><th>الفرع</th><th>أنشأ القيد</th><th>رحّل القيد</th><th>وقت الترحيل</th><th>المصدر</th><th>الحالة</th><th>إجراء</th></tr></thead>
              <tbody>{filteredJournals.map((entry) => <tr key={entry.id}><td className="code-cell">{entry.entry_number}</td><td>{entry.entry_date}</td><td>{entry.description}</td><td>{entry.branch_code}</td><td>{entry.created_by_name || "غير مسجل في السجل القديم"}</td><td>{entry.posted_by_name || (entry.status === "draft" ? "لم يُرحّل بعد" : "غير مسجل في السجل القديم")}</td><td>{entry.posted_at ? new Date(entry.posted_at).toLocaleString("ar-EG") : "—"}</td><td>{sourceNames[entry.source_type] || entry.source_type}</td><td><span className={`status-pill ${entry.status}`}>{statusNames[entry.status] || entry.status}</span></td><td><DocumentAuditHistoryButton companyId={companyId} documentId={entry.id} documentType="accounting.journalentry" /> {entry.status === "draft" ? <button className="subtle-button" onClick={() => { setJournalError(""); setSelectedJournal(entry); }}>مراجعة</button> : entry.status === "posted" && entry.source_type === "manual" && !entry.reversal_of ? <button className="subtle-button" disabled={reversingId === entry.id} onClick={() => void reverseJournal(entry)}>{reversingId === entry.id ? "جارٍ العكس…" : "عكس القيد"}</button> : entry.status === "posted" ? <span className="table-secondary-text">التصحيح من الوحدة المصدر</span> : "—"}</td></tr>)}</tbody></table>
              {!journalLoading && !filteredJournals.length && <div className="table-empty">لا توجد قيود مطابقة للبحث.</div>}</div>
            <div className="table-toolbar journal-pagination"><span className="module-count">صفحة {journalPage.toLocaleString("ar-EG")} — {journalCount.toLocaleString("ar-EG")} قيد</span><div className="toolbar-actions"><button className="subtle-button" disabled={!journalPreviousCursor || journalLoading} onClick={() => { setJournalCursor(journalPreviousCursor); setJournalPage((page) => Math.max(1, page - 1)); }}>السابق</button><button className="subtle-button" disabled={!journalNextCursor || journalLoading} onClick={() => { setJournalCursor(journalNextCursor); setJournalPage((page) => page + 1); }}>التالي</button></div></div></section>}

          {active === "trial-balance" && <section className="work-panel"><div className="work-panel-head"><div><h2>ميزان المراجعة</h2><p>أرصدة الحسابات من القيود المرحلة فقط — للشركة المحددة</p></div><span className="coming-soon">{trialBalance?.accounts.length ?? 0} حساب</span></div>
            <div className="asset-report-filters">
              <label>من تاريخ<input type="date" value={trialBalanceFrom} onChange={e=>setTrialBalanceFrom(e.target.value)}/></label>
              <label>إلى تاريخ<input type="date" value={trialBalanceTo} onChange={e=>setTrialBalanceTo(e.target.value)}/></label>
              <label className="checkbox-filter"><input type="checkbox" checked={excludeClosingEntries} onChange={e=>setExcludeClosingEntries(e.target.checked)}/> استبعاد قيود الإقفال</label>
            </div>
            {trialBalance && <><div className="metrics-grid report-metrics">
              <article className="metric-card"><div className="metric-top">إجمالي المدين</div><strong className="metric-value">{formatMoney(trialBalance.debit_total)}</strong></article>
              <article className="metric-card"><div className="metric-top">إجمالي الدائن</div><strong className="metric-value">{formatMoney(trialBalance.credit_total)}</strong></article>
              <article className="metric-card"><div className="metric-top">فرق حركة الفترة</div><strong className="metric-value">{Number(trialBalance.difference).toLocaleString("ar-EG", { maximumFractionDigits: 2 })}</strong></article>
              <article className="metric-card"><div className="metric-top">فرق ميزان آخر المدة</div><strong className="metric-value">{formatMoney(trialBalance.closing_debit_credit_difference)}</strong></article>
            </div><div className="table-toolbar"><input aria-label="البحث في ميزان المراجعة" value={trialBalanceSearch} onChange={e=>setTrialBalanceSearch(e.target.value)} placeholder="ابحث بكود الحساب أو اسمه…" /><span className="module-count">{trialBalance.accounts.filter(row => `${row.code} ${row.name_ar}`.toLocaleLowerCase().includes(trialBalanceSearch.trim().toLocaleLowerCase())).length.toLocaleString("ar-EG")} من {trialBalance.accounts.length.toLocaleString("ar-EG")} حساب</span></div><div className="data-table-wrap"><table><thead><tr><th>كود الحساب</th><th>اسم الحساب</th><th>رصيد أول المدة</th><th>مدين الفترة</th><th>دائن الفترة</th><th>صافي حركة الفترة</th><th>رصيد آخر المدة</th></tr></thead>
              <tbody>{trialBalance.accounts.filter(row => `${row.code} ${row.name_ar}`.toLocaleLowerCase().includes(trialBalanceSearch.trim().toLocaleLowerCase())).map((row) => <tr key={row.account_id}><td className="code-cell">{row.code}</td><td>{row.name_ar}</td><td>{formatMoney(row.opening_balance)}</td><td>{formatMoney(row.debit_total)}</td><td>{formatMoney(row.credit_total)}</td><td>{formatMoney(row.net_balance)}</td><td>{formatMoney(row.closing_balance)}</td></tr>)}{!trialBalance.accounts.some(row => `${row.code} ${row.name_ar}`.toLocaleLowerCase().includes(trialBalanceSearch.trim().toLocaleLowerCase())) && <tr><td colSpan={7} className="table-empty">لا توجد حسابات مطابقة للبحث.</td></tr>}</tbody></table></div></>}
            {!trialBalance && <div className="table-empty">{loading ? "جارٍ تحميل ميزان المراجعة…" : "لا توجد بيانات ميزان مراجعة."}</div>}
</section>}
          {active === "balance-sheet" && <FinancialStatementsPanel companyId={companyId} view="balance" />}
          {active === "income-statement" && <FinancialStatementsPanel companyId={companyId} view="income" />}
          {active === "general-ledger" && <LedgerAndEquityPanel companyId={companyId} view="ledger" />}
          {active === "equity-changes" && <LedgerAndEquityPanel companyId={companyId} view="equity" />}
          {active === "cash-flow-activity" && <CashFlowReportPanel companyId={companyId} />}
          {active === "cash-flow-direct" && <DirectCashFlowStatementPanel companyId={companyId} />}
          {active === "cash-flow-indirect" && <IndirectCashFlowReportPanel companyId={companyId} />}
          {active === "expense-analysis" && <Suspense fallback={panelFallback}><ExpenseAnalysisPanel companyId={companyId} branches={branches} /></Suspense>}
          {active === "party-statements" && <Suspense fallback={panelFallback}><PartyStatementsPanel companyId={companyId} currency={selectedCompany?.base_currency_code || ""} /></Suspense>}
          {active === "operational-reconciliation" && <Suspense fallback={panelFallback}><OperationalReconciliationPanel companyId={companyId} currency={selectedCompany?.base_currency_code || ""} branches={branches} /></Suspense>}
          {active === "tax" && <><TaxCodeSettingsPanel companyId={companyId} country={selectedCompany?.country} /><section className="work-panel"><VATReturnPanel companyId={companyId} country={selectedCompany?.country} /></section></>}
          {active === "backup" && <Suspense fallback={panelFallback}><BackupPanel /></Suspense>}
          {active === "customers" && <Suspense fallback={panelFallback}><CustomersPanel companyId={companyId} /></Suspense>}
          {active === "sales-workflow" && <Suspense fallback={panelFallback}><SalesPanel companyId={companyId} /></Suspense>}
          {active === "suppliers" && <Suspense fallback={panelFallback}><SuppliersPanel companyId={companyId} /></Suspense>}
          {active === "purchasing" && <Suspense fallback={panelFallback}><PurchasingPanel companyId={companyId} company={selectedCompany} activityAssignments={selectedCompany?.activity_assignments} primaryActivity={selectedCompany?.activity} /></Suspense>}
          {active === "inventory" && <Suspense fallback={panelFallback}><InventoryPanel companyId={companyId} currency={selectedCompany?.base_currency_code || ""} activityAssignments={selectedCompany?.activity_assignments} primaryActivity={selectedCompany?.activity} /></Suspense>}
          {active === "treasury" && companyId !== null && <Suspense fallback={panelFallback}><TreasuryPanel companyId={companyId} /></Suspense>}
          {active === "fixed-assets" && <Suspense fallback={panelFallback}><FixedAssetsPanel companyId={companyId} /></Suspense>}
          {active === "hr" && <Suspense fallback={panelFallback}><HrPayrollPanel companyId={companyId} baseCurrencyId={selectedCompany?.base_currency} country={selectedCompany?.country} /></Suspense>}
          {active === "audit" && <Suspense fallback={panelFallback}><SystemMonitorPanel companyId={companyId} auditOnly={membershipRole === "hr_manager" || membershipRole === "hr_auditor" || membershipRole === "internal_auditor"} /></Suspense>}
          {active === "approvals" && <Suspense fallback={panelFallback}><DiscountApprovalsPanel companyId={companyId} /></Suspense>}
          {active === "access" && <Suspense fallback={panelFallback}><CompanyAccessPanel companyId={companyId} /></Suspense>}
          {active === "setup" && <Suspense fallback={panelFallback}><CompanySetupPanel companies={companies} companyId={companyId} onCompanyCreated={(company) => { setCompanies((rows) => [...rows, company]); setCompanyId(company.id); setActive("setup"); }} onCompanyUpdated={(company) => setCompanies((rows) => rows.map((row) => row.id === company.id ? company : row))} onStructureChanged={async () => { if (!companyId) return; try { const [branchRows, yearRows] = await Promise.all([api.branches(companyId), api.fiscalYears(companyId)]); setBranches(branchRows.filter((row) => row.company === companyId)); setFiscalYears(yearRows.filter((row) => row.company === companyId)); setDraft((old) => ({ ...old, branch: String(branchRows.find((row) => row.is_active)?.id || ""), fiscal_year: String(yearRows.find((row) => row.status === "open")?.id || "") })); } catch (reason) { setJournalError(reason instanceof Error ? reason.message : "تعذر تحديث إعدادات الفرع والسنة المالية."); } }} /></Suspense>}
          {active === "about" && <AboutPanel />}
          {active === "my-account" && currentUser && <AccountSettingsPanel user={currentUser} onUserUpdated={(user) => { setCurrentUser(user); setThemePreference(user.theme_preference); }} />}
          {journalModal && <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setJournalModal(false); }}>
            <section className="journal-modal journal-entry-workspace" role="dialog" aria-modal="true" aria-labelledby="journal-title">
              <div className="modal-heading"><div><h2 id="journal-title">{reviewingJournal ? "مراجعة القيد قبل الحفظ" : "إنشاء قيد يومية"}</h2><p>{reviewingJournal ? "راجع بيانات القيد وإجمالياته، ثم احفظه كمسودة دون ترحيل." : "أدخل البيانات والتفاصيل ثم انتقل إلى المراجعة قبل الحفظ."}</p></div><button type="button" className="icon-button" onClick={() => setJournalModal(false)} aria-label="إغلاق">×</button></div>
              {journalError && <div className="error-banner">{journalError}</div>}
              {!reviewingJournal ? <form className="journal-form" onSubmit={(event) => { event.preventDefault(); if (validateDraft()) setReviewingJournal(true); }}>
                <label>رقم القيد<input required value={draft.entry_number} onChange={(e) => setDraft({ ...draft, entry_number: e.target.value })} /></label>
                <label>التاريخ<input required type="date" value={draft.entry_date} onChange={(e) => setDraft({ ...draft, entry_date: e.target.value })} /></label>
                <label>الفرع<select required value={draft.branch} onChange={(e) => setDraft({ ...draft, branch: e.target.value })}><option value="">اختر الفرع</option>{branches.map((b) => <option key={b.id} value={b.id}>{b.name_ar} ({b.code})</option>)}</select></label>
                <label>السنة المالية<select required value={draft.fiscal_year} onChange={(e) => setDraft({ ...draft, fiscal_year: e.target.value })}><option value="">اختر السنة</option>{fiscalYears.filter((y) => y.status === "open").map((y) => <option key={y.id} value={y.id}>{y.name} · مفتوحة</option>)}</select></label>
                 <label>نوع القيد<select required value={draft.source_type} onChange={(e) => setDraft({ ...draft, source_type: e.target.value as "manual" | "opening" | "closing" })}><option value="manual">قيد عادي</option><option value="opening">قيد افتتاحي</option><option value="closing">قيد إقفال</option></select></label>
                <label className="form-wide">البيان<input required value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></label>
                <div className="journal-lines-head form-wide"><div><strong>تفاصيل القيد</strong><span> أضف أي عدد من السطور حسب طبيعة العملية</span></div><button type="button" className="add-line-button" onClick={() => setJournalLines((rows) => [...rows, { account: "", debit: "", credit: "", description: "", cost_center: "" }])}>＋ إضافة سطر</button></div>
                <div className="journal-lines-wrap form-wide"><table className="journal-lines-table"><thead><tr><th>#</th><th>الحساب</th><th>البيان</th><th>مركز التكلفة</th><th>مدين</th><th>دائن</th><th></th></tr></thead><tbody>
                  {journalLines.map((line, index) => <tr key={index}><td>{index + 1}</td>
                    <td><select aria-label={"حساب السطر " + (index + 1)} value={line.account} onChange={(e) => setJournalLines((rows) => rows.map((row, i) => i === index ? { ...row, account: e.target.value } : row))}><option value="">اختر الحساب</option>{accounts.filter((a) => a.is_active && a.allow_posting && !a.is_group).map((a) => <option key={a.id} value={a.id}>{a.code} · {a.name_ar}</option>)}</select></td>
                    <td><input aria-label={"بيان السطر " + (index + 1)} value={line.description} onChange={(e) => setJournalLines((rows) => rows.map((row, i) => i === index ? { ...row, description: e.target.value } : row))} placeholder="اختياري" /></td>
                    <td><select aria-label={"مركز تكلفة السطر " + (index + 1)} value={line.cost_center} onChange={(e) => setJournalLines((rows) => rows.map((row, i) => i === index ? { ...row, cost_center: e.target.value } : row))}><option value="">بدون مركز تكلفة</option>{costCenters.map(center => <option key={center.id} value={center.id}>{center.code} · {center.name_ar}</option>)}</select></td>
                    <td><input aria-label={"مدين السطر " + (index + 1)} type="number" min="0" step="0.0001" value={line.debit} onChange={(e) => setJournalLines((rows) => rows.map((row, i) => i === index ? { ...row, debit: e.target.value, credit: e.target.value ? "0" : row.credit } : row))} placeholder="0.00" /></td>
                    <td><input aria-label={"دائن السطر " + (index + 1)} type="number" min="0" step="0.0001" value={line.credit} onChange={(e) => setJournalLines((rows) => rows.map((row, i) => i === index ? { ...row, credit: e.target.value, debit: e.target.value ? "0" : row.debit } : row))} placeholder="0.00" /></td>
                    <td><button type="button" className="remove-line-button" aria-label="حذف السطر" disabled={journalLines.length <= 2} onClick={() => setJournalLines((rows) => rows.filter((_, i) => i !== index))}>×</button></td></tr>)}
                </tbody></table></div>
                <div className="balance-preview form-wide"><div><span>إجمالي المدين</span><strong>{debitTotal.toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div><div><span>إجمالي الدائن</span><strong>{creditTotal.toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div><div className={Math.abs(journalDifference) <= 0.00005 ? "balance-ok" : "balance-warn"}><span>الفرق</span><strong>{journalDifference.toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong><small>{Math.abs(journalDifference) <= 0.00005 ? "القيد متوازن" : "القيد غير متوازن"}</small></div><small>{selectedCompany?.base_currency_code || ""}</small></div>
                <div className="form-actions form-wide"><button type="button" className="subtle-button" onClick={() => setJournalModal(false)}>إلغاء</button><button type="submit" className="primary-button">مراجعة القيد ←</button></div>
              </form> : <div className="journal-review"><div className="review-meta"><div><span>الشركة</span><strong>{selectedCompany?.name_ar || "—"}</strong></div><div><span>الفرع</span><strong>{branches.find((item) => item.id === Number(draft.branch))?.name_ar || "—"}</strong></div><div><span>السنة المالية</span><strong>{fiscalYears.find((item) => item.id === Number(draft.fiscal_year))?.name || "—"}</strong></div><div><span>رقم القيد</span><strong>{draft.entry_number || "—"}</strong></div><div><span>التاريخ</span><strong>{draft.entry_date}</strong></div><div className="review-description"><span>البيان</span><strong>{draft.description || "—"}</strong></div></div><div className="journal-lines-wrap"><table className="journal-lines-table"><thead><tr><th>#</th><th>الحساب</th><th>البيان</th><th>مركز التكلفة</th><th>مدين</th><th>دائن</th></tr></thead><tbody>{journalLines.map((line, index) => { const account = accounts.find((item) => item.id === Number(line.account)); const center = costCenters.find((item) => item.id === Number(line.cost_center)); return <tr key={index}><td>{index + 1}</td><td>{account ? `${account.code} · ${account.name_ar}` : "—"}</td><td>{line.description || draft.description || "—"}</td><td>{center ? `${center.code} · ${center.name_ar}` : "—"}</td><td>{(Number(line.debit) || 0).toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td><td>{(Number(line.credit) || 0).toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</td></tr>; })}</tbody></table></div><div className="review-totals"><div><span>إجمالي المدين</span><strong>{debitTotal.toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div><div><span>إجمالي الدائن</span><strong>{creditTotal.toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div><div><span>الفرق</span><strong>{journalDifference.toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong><small> {selectedCompany?.base_currency_code || ""} · متوازن</small></div></div><div className="form-actions"><button type="button" className="subtle-button" disabled={saving} onClick={() => setReviewingJournal(false)}>← تعديل البيانات</button><button type="button" className="primary-button" disabled={saving} onClick={() => void saveDraft()}>{saving ? "جارٍ الحفظ…" : "تأكيد وحفظ كمسودة"}</button></div></div>}
            </section>
          </div>}
          {selectedJournal && <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedJournal(null); }}>
<section className="journal-modal journal-detail-modal" role="dialog" aria-modal="true" aria-labelledby="saved-journal-title">
{journalError && <div className="error-banner">{journalError}</div>}<div className="modal-heading"><div><h2 id="saved-journal-title">مراجعة القيد {selectedJournal.entry_number}</h2><p>راجع تفاصيل المسودة قبل اتخاذ قرار الترحيل.</p></div><button type="button" className="icon-button" onClick={() => setSelectedJournal(null)} aria-label="إغلاق">×</button></div>
<div className="review-meta"><div><span>الشركة</span><strong>{selectedCompany?.name_ar || "—"}</strong></div><div><span>الفرع</span><strong>{selectedJournal.branch_code || "—"}</strong></div><div><span>السنة المالية</span><strong>{selectedJournal.fiscal_year_name || "—"}</strong></div><div><span>التاريخ</span><strong>{selectedJournal.entry_date}</strong></div><div className="review-description"><span>البيان</span><strong>{selectedJournal.description || "—"}</strong></div></div>
<div className="journal-lines-wrap"><table className="journal-lines-table"><thead><tr><th>#</th><th>الحساب</th><th>البيان</th><th>مدين</th><th>دائن</th></tr></thead><tbody>{selectedJournal.lines.map((line, index) => <tr key={line.id}><td>{index + 1}</td><td>{line.account_code} · {line.account_name}</td><td>{line.description || "—"}</td><td>{formatMoney(line.debit)}</td><td>{formatMoney(line.credit)}</td></tr>)}</tbody></table></div>
<div className="review-totals"><div><span>إجمالي المدين</span><strong>{selectedJournal.lines.reduce((sum, line) => sum + Number(line.debit), 0).toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div><div><span>إجمالي الدائن</span><strong>{selectedJournal.lines.reduce((sum, line) => sum + Number(line.credit), 0).toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div><div><span>الفرق</span><strong>{(selectedJournal.lines.reduce((sum, line) => sum + Number(line.debit), 0) - selectedJournal.lines.reduce((sum, line) => sum + Number(line.credit), 0)).toLocaleString("ar-EG", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong><small>{selectedCompany?.base_currency_code || ""}</small></div></div>
<div className="form-actions"><button type="button" className="subtle-button" onClick={() => setSelectedJournal(null)}>إغلاق</button><button type="button" className="primary-button" disabled={postingId === selectedJournal.id} onClick={() => postDraft(selectedJournal)}>{postingId === selectedJournal.id ? "جارٍ الترحيل…" : "اعتماد وترحيل القيد"}</button></div>
</section></div>}
          <footer className="page-footer"><span>© 2026 أحمد مصطفى الشاعر · Admrail ERP</span><button type="button" className="footer-about-link" onClick={() => setActive("about")}>حقوق الملكية وبيانات البرنامج</button><span>الإصدار V2 · 0.1.0</span></footer>
        </div>
      </main>
    </div>
  );
}
