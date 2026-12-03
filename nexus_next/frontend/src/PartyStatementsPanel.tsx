/*
 * دفتر الأستاذ المساعد للعملاء والموردين ضمن مركز التقارير.
 * يعرض حركة الأطراف حسب المستندات المرحلة مع نطاق الفرع ومطابقة الحسابات الرقابية.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import AdmIcon from "./AdmIcon";
import { formatMoney, sumDecimalToFixed } from "./formatters";
import {
  api, salesApi, purchasingApi,
  type Customer, type Supplier, type Branch, type CustomerStatement, type SupplierStatement, type SubledgerReconciliation,
} from "./api";

type Props = { companyId: number | null; currency: string };
type Statement = CustomerStatement | SupplierStatement;
type StatementRow = Statement["rows"][number];

const localDate = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
const money = (value: string | number, currency: string) => `${formatMoney(value)} ${currency}`.trim();
const documentLabel = (kind: string) => ({
  invoice: "فاتورة مبيعات",
  receipt: "سند قبض",
  receipt_reversal: "عكس سند قبض",
  receipt_batch: "سند قبض مجمع",
  receipt_batch_reversal: "عكس سند قبض مجمع",
  sales_return: "مردود مبيعات",
  sales_return_reversal: "عكس مردود مبيعات",
  fx_revaluation: "إعادة تقييم عملة",
  fx_revaluation_reversal: "عكس إعادة تقييم عملة",
  customer_refund: "رد مبلغ للعميل",
  customer_refund_reversal: "عكس رد مبلغ للعميل",
  payment: "دفعة",
  payment_reversal: "عكس دفعة",
  supplier_return: "مردود مشتريات",
  supplier_return_reversal: "عكس مردود مشتريات",
  supplier_refund: "استرداد من المورد",
  supplier_refund_reversal: "عكس استرداد من المورد",
  asset_invoice: "فاتورة شراء أصل",
  asset_payment: "سداد فاتورة أصل",
}[kind] || kind);

// عرض كشف حساب طرف واحد مع حركة تفصيلية ورصيد متحرك.
export default function PartyStatementsPanel({ companyId, currency }: Props) {
  const today = localDate(new Date());
  const [partyType, setPartyType] = useState<"customer" | "supplier">("customer");
  const [partyId, setPartyId] = useState("");
  const [dateFrom, setDateFrom] = useState(`${new Date().getFullYear()}-01-01`);
  const [dateTo, setDateTo] = useState(today);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchId, setBranchId] = useState("");
  const [reconciliation, setReconciliation] = useState<SubledgerReconciliation | null>(null);
  const [statement, setStatement] = useState<Statement | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [movementSearch, setMovementSearch] = useState("");
  const requestSequence = useRef(0);

  const parties = partyType === "customer" ? customers : suppliers;
  const selectedParty = useMemo(() => parties.find((party) => party.id === Number(partyId)), [parties, partyId]);
  const partyName = statement
    ? ("customer_name" in statement ? statement.customer_name : statement.supplier_name)
    : selectedParty?.name_ar || "";

  useEffect(() => {
    let active = true;
    setCustomers([]);
    setSuppliers([]);
    setBranches([]);
    setBranchId("");
    setPartyId("");
    setStatement(null);
    setReconciliation(null);
    setError("");
    if (!companyId) return () => { active = false; };
    Promise.all([api.customers(companyId), api.suppliers(companyId), api.branches(companyId)])
      .then(([customerRows, supplierRows, branchRows]) => {
        if (!active) return;
        setCustomers(customerRows.filter((item) => item.is_active));
        setSuppliers(supplierRows.filter((item) => item.is_active));
        setBranches(branchRows.filter((item) => item.is_active));
      })
      .catch((reason: Error) => { if (active) setError(reason.message || "تعذر تحميل قائمة العملاء والموردين."); });
    return () => { active = false; };
  }, [companyId]);

  useEffect(() => {
    setPartyId("");
    setStatement(null);
    setReconciliation(null);
    setError("");
  }, [partyType]);

  const load = async () => {
    if (!companyId || !partyId || !dateFrom || !dateTo || dateFrom > dateTo) {
      setError("اختر العميل أو المورد وحدد نطاق تاريخ صحيح.");
      return;
    }
    const requestId = ++requestSequence.current;
    setBusy(true);
    setError("");
    try {
      const selectedBranch = branchId ? Number(branchId) : undefined;
      const result = partyType === "customer"
        ? await salesApi.customerStatement(companyId, Number(partyId), dateFrom, dateTo, selectedBranch)
        : await purchasingApi.supplierStatement(companyId, Number(partyId), dateFrom, dateTo, selectedBranch);
      if (requestId === requestSequence.current) {
        setStatement(result);
        try {
          const controlReport = await api.subledgerReconciliation(companyId, dateTo, selectedBranch);
          if (requestId === requestSequence.current) setReconciliation(controlReport);
        } catch {
          if (requestId === requestSequence.current) setReconciliation(null);
        }
      }
    } catch (reason) {
      if (requestId === requestSequence.current) {
        setStatement(null);
        setError(reason instanceof Error ? reason.message : "تعذر تحميل كشف الحساب.");
      }
    } finally {
      if (requestId === requestSequence.current) setBusy(false);
    }
  };

  const rows: StatementRow[] = statement?.rows || [];
  const debitTotal = useMemo(() => sumDecimalToFixed(rows.map((row) => row.debit)), [rows]);
  const creditTotal = useMemo(() => sumDecimalToFixed(rows.map((row) => row.credit)), [rows]);
  const controlRow = reconciliation?.rows.find((row) => row.key === (partyType === "customer" ? "customers" : "suppliers"));
  const visibleRows = useMemo(() => rows.filter(row => `${row.date} ${documentLabel(row.document_type)} ${row.document_number} ${row.description}`.toLocaleLowerCase("ar").includes(movementSearch.trim().toLocaleLowerCase("ar"))), [rows, movementSearch]);
  const downloadCsv = () => {
    if (!statement) return;
    const values = [
      ["رصيد أول المدة", statement.opening_balance],
      ["إجمالي مدين الفترة", debitTotal],
      ["إجمالي دائن الفترة", creditTotal],
      ["رصيد آخر المدة", statement.closing_balance],
      ["التاريخ", "نوع المستند", "رقم المستند", "البيان", "مدين", "دائن", "الرصيد"],
      ...rows.map((row) => [row.date, documentLabel(row.document_type), row.document_number, row.description, row.debit, row.credit, row.balance]),
    ];
    const csv = "\uFEFF" + values.map((line) => line.map((value) => `"${String(value ?? "").replaceAll('"', '""')}"`).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${partyType}-subledger-${partyId}-${dateFrom}-${dateTo}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return <section className="work-panel party-statements-panel print-active">
    <div className="work-panel-head"><div><h2>دفتر الأستاذ المساعد — العملاء والموردون</h2><p>كشف تفصيلي لكل طرف، مع الرصيد الافتتاحي وحركة المدين والدائن والرصيد الختامي ومطابقة الحساب الرقابي</p></div><div className="report-actions"><span className="coming-soon">{busy ? "جارٍ التحميل…" : statement ? "كشف محدث" : "كشف تفصيلي"}</span>{statement && <><button type="button" className="subtle-button" onClick={downloadCsv}><AdmIcon name="export" size={16} /> تصدير CSV</button><button type="button" className="subtle-button" onClick={() => window.print()}><AdmIcon name="print" size={16} /> طباعة / PDF</button></>}</div></div>
    <div className="asset-report-filters">
      <label>نوع الحساب<select value={partyType} onChange={(event) => setPartyType(event.target.value as "customer" | "supplier")}><option value="customer">عميل</option><option value="supplier">مورد</option></select></label>
      <label>{partyType === "customer" ? "العميل" : "المورد"}<select value={partyId} onChange={(event) => { setPartyId(event.target.value); setStatement(null); setReconciliation(null); }}><option value="">اختر {partyType === "customer" ? "العميل" : "المورد"}</option>{parties.map((party) => <option key={party.id} value={party.id}>{party.code} — {party.name_ar}</option>)}</select></label>
      <label>الفرع<select value={branchId} onChange={(event) => { setBranchId(event.target.value); setStatement(null); setReconciliation(null); }}><option value="">كل الفروع المسموح بها</option>{branches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name_ar} ({branch.code})</option>)}</select></label>
      <label>من تاريخ<input type="date" value={dateFrom} max={dateTo} onChange={(event) => setDateFrom(event.target.value)} /></label>
      <label>إلى تاريخ<input type="date" value={dateTo} min={dateFrom} max={today} onChange={(event) => setDateTo(event.target.value)} /></label>
      <button type="button" className="primary-button" disabled={busy || !companyId || !partyId || dateFrom > dateTo} onClick={() => void load()}>{busy ? "جارٍ التحميل…" : <><AdmIcon name="check" size={16} /> عرض الكشف</>}</button>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {statement && <>
      <div className="metrics-grid report-metrics">
        <article className="metric-card"><div className="metric-top">الطرف</div><strong className="metric-value">{partyName}</strong></article>
        <article className="metric-card"><div className="metric-top">رصيد أول المدة</div><strong className="metric-value">{money(statement.opening_balance, currency)}</strong></article>
        <article className="metric-card"><div className="metric-top">مدين الفترة</div><strong className="metric-value">{money(debitTotal, currency)}</strong></article>
        <article className="metric-card"><div className="metric-top">دائن الفترة</div><strong className="metric-value">{money(creditTotal, currency)}</strong></article>
        <article className="metric-card"><div className="metric-top">رصيد آخر المدة</div><strong className="metric-value">{money(statement.closing_balance, currency)}</strong></article>
      </div>
      {controlRow && <section className="activity-panel subledger-control-panel">
        <div className="activity-title"><div><h3>مطابقة إجمالي الأستاذ المساعد مع الحساب الرقابي</h3><p>مطابقة إجمالي الحساب الرقابي، مع تفصيل رصيد الأستاذ العام والفرق لكل عميل أو مورد حسب القيود المرتبطة بمستنداته المرحلة.</p></div><span className={controlRow.status === "matched" ? "status-pill posted" : "status-pill draft"}>{controlRow.status === "matched" ? "متطابق" : controlRow.status === "difference" ? "يوجد فرق" : "يحتاج مراجعة"}</span></div>
        <div className="metrics-grid report-metrics">
          <article className="metric-card"><div className="metric-top">إجمالي الأستاذ المساعد</div><strong className="metric-value">{money(controlRow.subledger_balance || "0", currency)}</strong></article>
          <article className="metric-card"><div className="metric-top">رصيد الحساب الرقابي بالأستاذ العام</div><strong className="metric-value">{money(controlRow.gl_balance || "0", currency)}</strong></article>
          <article className="metric-card"><div className="metric-top">فرق المطابقة</div><strong className="metric-value">{money(controlRow.difference || "0", currency)}</strong></article>
        </div>
        <p className="asset-report-note">{controlRow.detail}</p>
        {!!controlRow.party_balances?.length && <div className="data-table-wrap">
          <table>
            <thead><tr><th>كود الطرف</th><th>اسم الطرف</th><th>رصيد الأستاذ المساعد</th><th>رصيد الأستاذ العام المرتبط</th><th>الفرق</th><th>القيود المرتبطة</th><th>الحالة</th></tr></thead>
            <tbody>{controlRow.party_balances.map((party) => <tr key={party.party_id}>
              <td className="code-cell">{party.code}</td><td>{party.name}</td>
              <td>{money(party.balance, currency)}</td>
              <td>{money(party.gl_balance || "0", currency)}</td>
              <td>{money(party.difference || "0", currency)}</td>
              <td>{party.source_journal_count ?? 0}</td>
              <td><span className={party.status === "matched" ? "status-pill posted" : "status-pill draft"}>{party.status === "matched" ? "متطابق" : "يوجد فرق"}</span></td>
            </tr>)}</tbody>
          </table>
          {(controlRow.party_count || 0) > (controlRow.party_balances?.length || 0) && <p className="asset-report-note">يتم عرض أعلى 100 طرف حسب قيمة الرصيد من إجمالي {controlRow.party_count} طرف.</p>}
        </div>}
      </section>}

      <div className="work-panel-head"><div><h3>حركة الحساب</h3><p>{statement.date_from || dateFrom} إلى {statement.date_to || dateTo}</p></div></div>
      <div className="table-toolbar"><input aria-label="البحث في حركة كشف الحساب" placeholder="ابحث برقم المستند أو البيان أو التاريخ…" value={movementSearch} onChange={event=>setMovementSearch(event.target.value)}/><span className="module-count">{visibleRows.length} من {rows.length} حركة</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>النوع</th><th>رقم المستند</th><th>البيان</th><th>مدين</th><th>دائن</th><th>الرصيد المتحرك</th></tr></thead><tbody>
        {visibleRows.map((row, index) => <tr key={`${row.document_type}-${row.document_number}-${index}`}><td>{row.date}</td><td>{documentLabel(row.document_type)}</td><td className="code-cell">{row.document_number}</td><td>{row.description}</td><td>{money(row.debit, currency)}</td><td>{money(row.credit, currency)}</td><td>{money(row.balance, currency)}</td></tr>)}
      </tbody></table>{!rows.length && <div className="table-empty">لا توجد حركات للطرف خلال الفترة المحددة.</div>}{rows.length>0&&!visibleRows.length&&<div className="table-empty">لا توجد حركات مطابقة للبحث.</div>}</div>
    </>}
    {!statement && !busy && !error && <div className="table-empty">اختر عميلًا أو موردًا لفتح دفتره المساعد وعرض حركاته.</div>}
  </section>;
}
