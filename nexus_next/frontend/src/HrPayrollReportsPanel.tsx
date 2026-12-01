import { useState } from "react";
import { formatMoney } from "./formatters";
import { hrApi, type HrStatutoryPayrollReport } from "./api";
import AdmIcon from "./AdmIcon";

type ReportType = HrStatutoryPayrollReport["report_type"];
const reportLabels: Record<ReportType,string> = {
  payroll:"كشف تفصيلي للمرتبات",
  tax:"كشف ضريبة المرتبات",
  insurance:"كشف التأمينات الاجتماعية",
  loans:"كشف السلف والأقساط المخصومة",
  cost:"تكلفة العاملين على الشركة",
  reconciliation:"مطابقة قيود المرتبات مع اليومية",
};
const cycleLabels: Record<string,string> = {
  posted:"مرحّلة", payment_pending:"بانتظار اعتماد الصرف", paid:"تم الصرف",
};
const money = (value:string|number|undefined|null) => formatMoney(value ?? "0");
const csvCell = (value:unknown) => {
  const text = String(value ?? "");
  const safe = /^\s*[=+\-@]/.test(text) ? "'" + text : text;
  return '"' + safe.replace(/"/g,'""') + '"';
};

export default function HrPayrollReportsPanel({companyId,country}:{companyId:number|null;country?:"EG"|"SA"}) {
  const today = new Date().toISOString().slice(0,10);
  const [reportType,setReportType] = useState<ReportType>("payroll");
  const [dateFrom,setDateFrom] = useState(new Date(new Date().getFullYear(),0,1).toISOString().slice(0,10));
  const [dateTo,setDateTo] = useState(today);
  const [report,setReport] = useState<HrStatutoryPayrollReport|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");

  async function load() {
    if(!companyId) return;
    setBusy(true); setError("");
    try { setReport(await hrApi.statutoryPayrollReport(companyId,dateFrom,dateTo,reportType)); }
    catch(e) { setError(e instanceof Error?e.message:"تعذر تحميل التقرير."); }
    finally { setBusy(false); }
  }

  function exportCsv() {
    if(!report) return;
    const headers = reportType==="payroll"
      ? ["كود الموظف","الموظف","الفرع","القسم","العملة","الفترة","الأساسي","الاستحقاقات","استقطاعات الموظف","حصة الشركة","الصافي","تكلفة الشركة","الحالة"]
      : reportType==="cost"
      ? ["كود الموظف","الموظف","الفرع","القسم","العملة","الفترة","تكلفة الشركة","الصافي","حصة الشركة","الحالة"]
      : reportType==="reconciliation" ? ["الفرع","الفترة","نوع القيد","رقم القيد","التاريخ","العملة","مدين","دائن","الفرق","الحالة"] : reportType==="insurance" ? ["كود الموظف","الموظف","الرقم التأميني","الفرع","القسم","العملة","الفترة","البند","النوع","وعاء التأمينات","القيمة","الحالة"] : ["كود الموظف","الموظف","الفرع","القسم","العملة","الفترة","البند","النوع","الوعاء / الأساس","القيمة","تاريخ الاستحقاق","الحالة"];
    const rows = report.rows.map(row => reportType==="reconciliation"
      ? [row.branch,row.period_start+" - "+row.period_end,row.journal_type,row.entry_number,row.entry_date,row.currency,row.debit,row.credit,row.difference,row.balanced?"متزن":"يحتاج مراجعة"]
      : reportType==="payroll"
      ? [row.employee_code,row.employee_name,row.branch,row.department,row.currency,`${row.period_start} - ${row.period_end}`,row.basic_salary,row.earnings,row.employee_deductions,row.employer_share,row.net_pay,row.company_cost,cycleLabels[row.cycle_status]||row.cycle_status]
      : reportType==="cost"
      ? [row.employee_code,row.employee_name,row.branch,row.department,row.currency,`${row.period_start} - ${row.period_end}`,row.company_cost,row.net_pay,row.employer_share,cycleLabels[row.cycle_status]||row.cycle_status]
      : reportType==="insurance" ? [row.employee_code,row.employee_name,row.insurance_number,row.branch,row.department,row.currency,`${row.period_start} - ${row.period_end}`,row.name,row.share_type==="employer"?"حصة الشركة":"حصة الموظف",row.base_amount,row.amount,cycleLabels[row.cycle_status]||row.cycle_status] : [row.employee_code,row.employee_name,row.branch,row.department,row.currency,`${row.period_start} - ${row.period_end}`,row.name,row.share_type==="employer"?"حصة الشركة":row.share_type==="employee"?"حصة الموظف":row.kind,row.base_amount,row.amount,row.due_date,cycleLabels[row.cycle_status]||row.cycle_status]);
    const csv=[headers,...rows].map(row=>row.map(csvCell).join(",")).join("\r\n");
    const blob=new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"});
    const url=URL.createObjectURL(blob); const anchor=document.createElement("a");
    anchor.href=url; anchor.download=`hr-${reportType}-${report.date_from}-${report.date_to}.csv`;
    anchor.click(); URL.revokeObjectURL(url);
  }

  if(!companyId) return <div className="table-empty">اختر الشركة لعرض تقارير الرواتب.</div>;
  const taxNotApplicable = country==="SA" && reportType==="tax";
  return <section className="report-drilldown hr-payroll-reports">
    <div className="section-heading"><div><h2>تقارير الرواتب والتسويات</h2><p>التقارير تعتمد على نتائج دورات المرتبات المرحلة أو الجاري اعتماد صرفها أو المصروفة؛ لا تشمل المسودات أو الدورات غير المعتمدة.</p></div></div>
    <div className="asset-report-filters">
      <label>نوع التقرير<select value={reportType} onChange={e=>{setReportType(e.target.value as ReportType);setReport(null);}}>
        <option value="payroll">كشف تفصيلي للمرتبات</option>
        <option value="tax">كشف ضريبة المرتبات</option>
        <option value="insurance">كشف التأمينات الاجتماعية</option>
        <option value="loans">كشف السلف والأقساط</option>
        <option value="cost">تكلفة العاملين على الشركة</option><option value="reconciliation">مطابقة قيود المرتبات</option>
      </select></label>
      <label>من تاريخ<input type="date" value={dateFrom} onChange={e=>setDateFrom(e.target.value)}/></label>
      <label>إلى تاريخ<input type="date" value={dateTo} onChange={e=>setDateTo(e.target.value)}/></label>
      <button type="button" className="primary-button" disabled={busy||dateFrom>dateTo||taxNotApplicable} onClick={()=>void load()}>{busy?"جارٍ التحميل…":<><AdmIcon name="reports" size={16} /> عرض التقرير</>}</button>
    </div>
    {taxNotApplicable&&<p className="asset-report-note">لا تطبق ضريبة دخل على رواتب الموظفين في السعودية؛ تقرير الضريبة غير متاح لهذه الشركة.</p>}
    {error&&<p className="form-error" role="alert">{error}</p>}
    {report&&<>
      <div className="section-heading"><div><h3>{reportLabels[reportType]}</h3><p>{report.date_from} — {report.date_to} · {report.row_count} سجل</p></div>
        <div className="report-actions"><button type="button" className="subtle-button" onClick={exportCsv}><AdmIcon name="export" size={16} /> تصدير CSV (Excel)</button><button type="button" className="subtle-button" onClick={()=>window.print()}><AdmIcon name="print" size={16} /> طباعة / PDF</button></div>
      </div>
      <p className="asset-report-note">{report.currency_note}</p>
      <div className="metrics-grid report-metrics">
        {Object.entries(report.totals_by_currency).map(([currency,total])=><article className="metric-card" key={currency}>
          <div className="metric-top">إجمالي {currency}</div>
          <strong className="metric-value">{reportType==="reconciliation"?money(total.debit):money(total.amount)}</strong>
          {reportType==="reconciliation"&&<small>الدائن: {money(total.credit)} · الفرق: {money(total.difference)}</small>}
          {reportType==="tax"&&<small>الوعاء الضريبي المسجل: {money(total.taxable_base)}</small>}
          {reportType==="insurance"&&<small>وعاء التأمينات: {money(total.insurance_base)} · الموظف: {money(total.employee_share)} · الشركة: {money(total.employer_share)}</small>}
          {(reportType==="payroll"||reportType==="cost")&&<small>استقطاعات الموظفين: {money(total.employee_share)} · حصة الشركة: {money(total.employer_share)}</small>}
        </article>)}
      </div>
      <div className="data-table-wrap"><table>
        {reportType==="reconciliation" ? <>
          <thead><tr><th>الفرع</th><th>الفترة</th><th>نوع القيد</th><th>رقم القيد</th><th>التاريخ</th><th>العملة</th><th>مدين</th><th>دائن</th><th>الفرق</th><th>الحالة</th></tr></thead>
          <tbody>{report.rows.map((row,index)=><tr key={row.entry_id||index}><td>{row.branch}</td><td>{row.period_start} — {row.period_end}</td><td>{row.journal_type}</td><td>{row.entry_number}</td><td>{row.entry_date}</td><td>{row.currency}</td><td>{money(row.debit)}</td><td>{money(row.credit)}</td><td>{money(row.difference)}</td><td>{row.balanced?"متزن ومرحّل":"يحتاج مراجعة"}</td></tr>)}</tbody>
        </> : <>
          <thead><tr><th>كود الموظف</th><th>الموظف</th><th>الفرع</th><th>القسم</th><th>الفترة</th>
            {reportType==="payroll"&&<><th>الأساسي</th><th>الاستحقاقات</th><th>الاستقطاعات</th><th>حصة الشركة</th><th>الصافي</th><th>تكلفة الشركة</th></>}
            {reportType==="cost"&&<><th>الصافي</th><th>حصة الشركة</th><th>تكلفة الشركة</th></>}
            {reportType==="insurance"&&<th>الرقم التأميني</th>}
            {(reportType==="tax"||reportType==="insurance"||reportType==="loans")&&<><th>البند</th><th>{reportType==="tax"?"الوعاء الضريبي":reportType==="insurance"?"وعاء التأمينات":"رقم القسط"}</th><th>النوع</th><th>القيمة</th><th>تاريخ الاستحقاق</th></>}
            <th>حالة الدورة</th></tr></thead>
          <tbody>{report.rows.map((row,index)=><tr key={`${row.cycle_id}-${row.employee_id}-${row.installment_id||row.code||index}`}>
            <td>{row.employee_code}</td><td>{row.employee_name}</td><td>{row.branch}</td><td>{row.department||"—"}</td><td>{row.period_start} — {row.period_end}</td>
            {reportType==="payroll"&&<><td>{money(row.basic_salary)}</td><td>{money(row.earnings)}</td><td>{money(row.employee_deductions)}</td><td>{money(row.employer_share)}</td><td><strong>{money(row.net_pay)}</strong></td><td>{money(row.company_cost)}</td></>}
            {reportType==="cost"&&<><td>{money(row.net_pay)}</td><td>{money(row.employer_share)}</td><td><strong>{money(row.company_cost)}</strong></td></>}
            {reportType==="insurance"&&<td>{row.insurance_number||"—"}</td>}
            {(reportType==="tax"||reportType==="insurance"||reportType==="loans")&&<><td>{row.name||row.code||"—"}</td><td>{reportType==="loans"?(row.installment_id??"—"):money(row.base_amount)}</td><td>{row.share_type==="employer"?"حصة الشركة":row.share_type==="employee"?"حصة الموظف":row.kind==="deduction"?"استقطاع":"—"}</td><td><strong>{money(row.amount)}</strong></td><td>{row.due_date||"—"}</td></>}
            <td>{cycleLabels[row.cycle_status]||row.cycle_status}</td>
          </tr>)}</tbody>
        </>}
      </table>{!report.rows.length&&<div className="table-empty">لا توجد بيانات ضمن الفترة المحددة. تأكد من ترحيل دورة المرتبات واحتساب البنود القانونية.</div>}</div>
    </>}
  </section>;
}
