import { useMemo, useState } from "react";
import AdmIcon from "./AdmIcon";
import { formatMoney } from "./formatters";
import { hrApi, type HrEmployee, type HrEmployeePayReport, type HrSalaryHistory } from "./api";

const statusLabels: Record<string,string> = {
  posted:"مرحّلة", payment_pending:"بانتظار اعتماد الصرف", paid:"تم الصرف",
};
const kindLabels: Record<string,string> = { earning:"استحقاق", deduction:"خصم", employer_share:"حصة صاحب العمل" };
const csvCell = (value: unknown) => {
  const text = String(value ?? "");
  const safe = /^\s*[=+@-]/.test(text) ? "'" + text : text;
  return '"' + safe.replace(/"/g,'""') + '"';
};

export default function HrEmployeeAnnualLedgerPanel({companyId,employees}:{companyId:number|null;employees:HrEmployee[]}) {
  const currentYear = new Date().getFullYear();
  const [employeeId,setEmployeeId] = useState("");
  const [year,setYear] = useState(String(currentYear));
  const [report,setReport] = useState<HrEmployeePayReport|null>(null);
  const [salaryHistory,setSalaryHistory] = useState<HrSalaryHistory[]>([]);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [loadedEmployeeId,setLoadedEmployeeId] = useState<number|null>(null);
  const selected = employees.find(item=>item.id===Number(employeeId));
  const employeeReport = report?.employees.find(item=>item.employee_id===Number(employeeId)) ?? null;
  const yearOptions = useMemo(()=>Array.from({length:8},(_,index)=>String(currentYear-index)),[currentYear]);

  async function loadLedger() {
    if(!companyId || !employeeId) return;
    const start = `${year}-01-01`;
    const end = `${year}-12-31`;
    setBusy(true); setError("");
    try {
      const [nextReport,nextHistory] = await Promise.all([
        hrApi.employeePayReport(companyId,start,end,undefined,Number(employeeId)),
        hrApi.salaryHistory(Number(employeeId)),
      ]);
      setReport(nextReport);
      setSalaryHistory(nextHistory.filter(item=>item.effective_date.startsWith(year)));
      setLoadedEmployeeId(Number(employeeId));
    } catch(reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحميل السجل المالي للموظف.");
    } finally { setBusy(false); }
  }

  function exportLedger() {
    if(!employeeReport && !salaryHistory.length) return;
    const rows: (string|number)[][] = [
      ["الفترة / تاريخ السريان","تاريخ الصرف","البند","النوع","القيمة","حالة الدورة","تفاصيل / رقم القيد"],
    ];
    for(const period of employeeReport?.periods ?? []) {
      if(period.lines.length) {
        for(const line of period.lines) rows.push([
          `${period.period_start} - ${period.period_end}`,period.payment_date,line.name,
          kindLabels[line.kind]||line.kind,line.amount,statusLabels[period.status]||period.status,
          period.journal_entries.map(entry=>entry.journal_entry_id).join(" / "),
        ]);
      } else {
        rows.push([`${period.period_start} - ${period.period_end}`,period.payment_date,"إجمالي الدورة","",period.net_pay,statusLabels[period.status]||period.status,""]);
      }
    }
    for(const item of salaryHistory) rows.push([
      item.effective_date,"","تغيير الراتب",
      item.change_type==="annual_raise"?"زيادة سنوية":item.change_type==="promotion"?"ترقية":item.change_type==="adjustment"?"تعديل":item.change_type,
      item.new_salary,"سجل تاريخي",
      `السابق: ${item.previous_salary} · الفرق: ${Number(item.new_salary)-Number(item.previous_salary)} · السبب: ${item.reason||"—"}`,
    ]);
    const csv="\uFEFF"+rows.map(row=>row.map(csvCell).join(",")).join("\r\n");
    const blob=new Blob([csv],{type:"text/csv;charset=utf-8"});
    const url=URL.createObjectURL(blob); const anchor=document.createElement("a");
    anchor.href=url; anchor.download=`employee-${selected?.code||employeeId}-ledger-${year}.csv`;
    anchor.click(); URL.revokeObjectURL(url);
  }

  if(!companyId) return <div className="table-empty">اختر الشركة لعرض السجل المالي.</div>;
  return <section className="report-drilldown">
    <div className="section-heading"><div><h2>السجل المالي السنوي للموظف</h2><p>كشف تاريخي يجمع دورات المرتبات المرحلة أو الجاري اعتماد صرفها أو المصروفة، مع تفاصيل البنود وسجل تغييرات الراتب.</p></div></div>
    <div className="asset-report-filters">
      <label>الموظف<select value={employeeId} onChange={event=>{setEmployeeId(event.target.value);setReport(null);setSalaryHistory([]);setLoadedEmployeeId(null);}}><option value="">اختر الموظف</option>{employees.map(item=><option key={item.id} value={item.id}>{item.code} — {item.full_name_ar}</option>)}</select></label>
      <label>السنة المالية<select value={year} onChange={event=>{setYear(event.target.value);setReport(null);setLoadedEmployeeId(null);}}>{yearOptions.map(item=><option key={item} value={item}>{item}</option>)}</select></label>
      <button type="button" className="primary-button" disabled={busy||!employeeId} onClick={()=>void loadLedger()}>{busy?"جارٍ التحميل…":<><AdmIcon name="reports" size={16}/> عرض السجل</>}</button>
      <button type="button" className="subtle-button" disabled={!employeeReport&&!salaryHistory.length} onClick={exportLedger}><AdmIcon name="export" size={16}/> تصدير CSV</button>
      <button type="button" className="subtle-button" disabled={!employeeReport} onClick={()=>window.print()}><AdmIcon name="print" size={16}/> طباعة / PDF</button>
    </div>
    {error&&<p className="form-error" role="alert">{error}</p>}
    {!employeeId&&<div className="table-empty">اختر موظفًا وسنة مالية لعرض كشفه السنوي.</div>}
    {loadedEmployeeId===Number(employeeId)&&selected&&<>
      <div className="section-heading"><div><h3>{selected.full_name_ar}</h3><p>كود الموظف: {selected.code} · {selected.branch_name} · {selected.department_name||"بدون قسم"} · العملة: {selected.currency_code}</p></div><span className="module-count">{year}</span></div>
      {employeeReport ? <>
        <div className="metrics-grid report-metrics">
          <article className="metric-card"><div className="metric-top">إجمالي الاستحقاقات</div><strong className="metric-value">{formatMoney(employeeReport.earnings)}</strong></article>
          <article className="metric-card"><div className="metric-top">إجمالي الخصومات</div><strong className="metric-value">{formatMoney(employeeReport.employee_deductions)}</strong></article>
          <article className="metric-card"><div className="metric-top">صافي المستحق</div><strong className="metric-value">{formatMoney(employeeReport.net_pay)}</strong></article>
          <article className="metric-card"><div className="metric-top">تكلفة الشركة</div><strong className="metric-value">{formatMoney(employeeReport.company_cost)}</strong></article>
        </div>
        <p className="asset-report-note">عدد دورات المرتبات: {employeeReport.cycle_count} · حصة صاحب العمل: {formatMoney(employeeReport.employer_share)} · القيم بعملة الموظف ({employeeReport.currency})، ولا يتم خلط العملات.</p>
        <div className="section-heading"><div><h3>حركات المرتبات التفصيلية</h3><p>كل بند معروض من لقطة الاحتساب التاريخية للدورة، ولا يؤدي فتح السجل إلى تعديل أي قيد أو رصيد.</p></div></div>
        <div className="data-table-wrap"><table><thead><tr><th>الفترة</th><th>تاريخ الصرف</th><th>الأساسي وقت الاحتساب</th><th>الاستحقاقات</th><th>الخصومات</th><th>حصة الشركة</th><th>الصافي</th><th>الحالة</th><th>التفاصيل</th></tr></thead><tbody>
          {employeeReport.periods.map(period=><tr key={period.cycle_id}>
            <td>{period.period_start} — {period.period_end}</td><td>{period.payment_date}</td><td>{formatMoney(period.basic_salary)}</td>
            <td>{formatMoney(period.earnings)}</td><td>{formatMoney(period.employee_deductions)}</td><td>{formatMoney(period.employer_share)}</td><td><strong>{formatMoney(period.net_pay)}</strong></td><td>{statusLabels[period.status]||period.status}</td>
            <td><details><summary>عرض البنود والقيود</summary>
              <div className="data-table-wrap"><table><thead><tr><th>البند</th><th>النوع</th><th>القيمة</th><th>طريقة / أساس الاحتساب</th></tr></thead><tbody>
                {period.lines.map((line,index)=><tr key={`${period.cycle_id}-${line.code}-${index}`}><td>{line.name}</td><td>{kindLabels[line.kind]||line.kind}</td><td>{formatMoney(line.amount)}</td><td>{Object.entries(line.calculation||{}).map(([key,value])=>`${key}: ${String(value)}`).join(" · ")||"—"}</td></tr>)}
                {!period.lines.length&&<tr><td colSpan={4}>لا توجد تفاصيل بنود محفوظة لهذه الدورة.</td></tr>}
              </tbody></table></div>
              <p className="asset-report-note">أرقام القيود: {period.journal_entries.length?period.journal_entries.map(entry=>`استحقاق #${entry.journal_entry_id}${entry.payment_journal_entry_id? ` / صرف #${entry.payment_journal_entry_id}`:""}`).join(" · "):"لا يوجد قيد مرتبط على مستوى الدورة."}</p>
              <p className="asset-report-note">تاريخ الترحيل: {period.posted_at?new Date(period.posted_at).toLocaleString("ar-EG"):"—"} · تاريخ الصرف الفعلي: {period.paid_at?new Date(period.paid_at).toLocaleString("ar-EG"):"لم يتم الصرف بعد"}</p>
            </details></td>
          </tr>)}
        </tbody></table>{!employeeReport.periods.length&&<div className="table-empty">لا توجد دورات مرتبات معتمدة خلال السنة المحددة.</div>}</div>
      </> : <div className="table-empty">لا توجد دورات مرتبات مرحلة أو مصروفة لهذا الموظف خلال {year}.</div>}
      <div className="section-heading" style={{marginTop:24}}><div><h3>تاريخ تغييرات الراتب</h3><p>قرارات الزيادة والترقيات والتعديلات المسجلة بتاريخ سريانها.</p></div><span className="module-count">{salaryHistory.length} تغيير</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>تاريخ السريان</th><th>الراتب السابق</th><th>الراتب الجديد</th><th>الفرق</th><th>نوع التغيير</th><th>السبب</th><th>سجل بواسطة</th></tr></thead><tbody>
        {salaryHistory.map(item=><tr key={item.id}><td>{item.effective_date}</td><td>{formatMoney(item.previous_salary)}</td><td>{formatMoney(item.new_salary)}</td><td>{formatMoney(Number(item.new_salary)-Number(item.previous_salary))}</td><td>{{annual_raise:"زيادة سنوية",promotion:"ترقية",adjustment:"تعديل"}[item.change_type]}</td><td>{item.reason||"—"}</td><td>{item.changed_by_name||"—"}</td></tr>)}
      </tbody></table>{!salaryHistory.length&&<div className="table-empty">لا توجد تغييرات راتب مسجلة في هذه السنة.</div>}</div>
    </>}
  </section>;
}
