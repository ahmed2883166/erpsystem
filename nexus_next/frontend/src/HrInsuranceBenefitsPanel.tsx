import { useEffect, useMemo, useState, type FormEvent } from "react";
import { hrApi, type HrEmployee, type HrInsuranceEvent, type HrEmployeeBenefit } from "./api";
import AdmIcon from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";

const actionLabels: Record<HrInsuranceEvent["action"], string> = {
  enrolled: "اشتراك جديد", wage_changed: "تعديل الأجر التأميني",
  suspended: "إيقاف مؤقت", reactivated: "إعادة تفعيل", withdrawn: "استبعاد نهائي",
};
const benefitLabels: Record<HrEmployeeBenefit["benefit_type"], string> = {
  health: "رعاية طبية", life: "تأمين حياة", transport: "انتقالات",
  meals: "وجبات", housing: "سكن", other: "أخرى",
};
const benefitStatus: Record<HrEmployeeBenefit["status"], string> = {
  active: "سارية", suspended: "موقوفة", ended: "منتهية",
};

export default function HrInsuranceBenefitsPanel({ companyId, employees }: { companyId: number | null; employees: HrEmployee[] }) {
  const today = new Date().toISOString().slice(0, 10);
  const [events, setEvents] = useState<HrInsuranceEvent[]>([]);
  const [benefits, setBenefits] = useState<HrEmployeeBenefit[]>([]);
  const [eventDraft, setEventDraft] = useState({employee:"",action:"enrolled" as HrInsuranceEvent["action"],effective_date:today,insurance_wage_snapshot:"",reference:"",notes:""});
  const [benefitDraft, setBenefitDraft] = useState({employee:"",benefit_type:"health" as HrEmployeeBenefit["benefit_type"],name:"",provider:"",policy_reference:"",effective_from:today,effective_to:"",monthly_company_cost:"0",monthly_employee_share:"0",notes:""});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const employeeMap = useMemo(() => new Map(employees.map(e => [e.id, e])), [employees]);

  async function load() {
    if (!companyId) { setEvents([]); setBenefits([]); return; }
    const [eventRows, benefitRows] = await Promise.all([
      hrApi.insuranceEvents(companyId), hrApi.employeeBenefits(companyId),
    ]);
    setEvents(eventRows); setBenefits(benefitRows);
  }

  useEffect(() => {
    let active = true;
    if (!companyId) { setEvents([]); setBenefits([]); return () => { active = false; }; }
    Promise.all([hrApi.insuranceEvents(companyId), hrApi.employeeBenefits(companyId)])
      .then(([eventRows, benefitRows]) => { if (active) { setEvents(eventRows); setBenefits(benefitRows); } })
      .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "تعذر تحميل التأمينات والمزايا."); });
    return () => { active = false; };
  }, [companyId]);

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); await load(); setNotice(success); return true; }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ العملية."); return false; }
    finally { setBusy(false); }
  }

  async function submitInsurance(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!eventDraft.employee) return;
    const ok = await run(() => hrApi.createInsuranceEvent({
      employee:Number(eventDraft.employee), action:eventDraft.action, effective_date:eventDraft.effective_date,
      insurance_wage_snapshot:eventDraft.insurance_wage_snapshot || "0", reference:eventDraft.reference, notes:eventDraft.notes,
    }), "تم تسجيل الحركة التأمينية وتحديث حالة الموظف.");
    if (ok) setEventDraft(old => ({...old, action:"enrolled", effective_date:today, insurance_wage_snapshot:"", reference:"", notes:""}));
  }

  async function submitBenefit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!benefitDraft.employee || !benefitDraft.name.trim()) return;
    const ok = await run(() => hrApi.createEmployeeBenefit({
      employee:Number(benefitDraft.employee), benefit_type:benefitDraft.benefit_type, name:benefitDraft.name.trim(),
      provider:benefitDraft.provider, policy_reference:benefitDraft.policy_reference,
      effective_from:benefitDraft.effective_from, effective_to:benefitDraft.effective_to || null,
      monthly_company_cost:benefitDraft.monthly_company_cost, monthly_employee_share:benefitDraft.monthly_employee_share,
      status:"active", notes:benefitDraft.notes,
    }), "تم تسجيل ميزة الموظف.");
    if (ok) setBenefitDraft(old => ({...old, name:"", provider:"", policy_reference:"", effective_from:today, effective_to:"", monthly_company_cost:"0", monthly_employee_share:"0", notes:""}));
  }

  async function endBenefit(row: HrEmployeeBenefit) {
    await run(() => hrApi.updateEmployeeBenefit(row.id, {status:"ended", effective_to:today}), "تم إنهاء الميزة مع الاحتفاظ بسجلها التاريخي.");
  }

  if (!companyId) return <div className="table-empty">اختر الشركة لإدارة التأمينات والمزايا.</div>;
  const selectedEmployee = employees.find(e => e.id === Number(eventDraft.employee));
  const eventActions = selectedEmployee?.is_insured
    ? (["wage_changed","suspended","withdrawn"] as HrInsuranceEvent["action"][]).concat([])
    : (["enrolled","reactivated"] as HrInsuranceEvent["action"][]);
  return <section className="report-drilldown">
    <div className="section-heading"><div><h2>التأمينات والمزايا</h2><p>سجل تأميني تاريخي، وتسجيل المزايا الصحية والاجتماعية وتكلفتها على الشركة وحصة الموظف.</p></div><span className="module-count">{events.length} حركة تأمينية · {benefits.length} ميزة</span></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="form-success" role="status">{notice}</p>}
    <h3>حركة التأمينات الاجتماعية</h3>
    <form className="journal-form" onSubmit={submitInsurance}>
      <label>الموظف<select required value={eventDraft.employee} onChange={e=>{const employee=employees.find(x=>x.id===Number(e.target.value));setEventDraft(v=>({...v,employee:e.target.value,action:employee?.is_insured?"wage_changed":"enrolled",insurance_wage_snapshot:employee?.insurance_wage||""}));}}><option value="">اختر الموظف</option>{employees.filter(x=>x.status!=="resigned"&&x.status!=="retired").map(x=><option key={x.id} value={x.id}>{x.code} — {x.full_name_ar}</option>)}</select></label>
      <label>نوع الحركة<select value={eventDraft.action} onChange={e=>setEventDraft(v=>({...v,action:e.target.value as HrInsuranceEvent["action"]}))}>{eventActions.map(a=><option key={a} value={a}>{actionLabels[a]}</option>)}</select></label>
      <label>تاريخ السريان<input required type="date" value={eventDraft.effective_date} onChange={e=>setEventDraft(v=>({...v,effective_date:e.target.value}))}/></label>
      <label>الأجر التأميني<input type="number" min="0" step="0.0001" value={eventDraft.insurance_wage_snapshot} onChange={e=>setEventDraft(v=>({...v,insurance_wage_snapshot:e.target.value}))} disabled={["suspended","withdrawn"].includes(eventDraft.action)}/></label>
      <label>مرجع المستند<input maxLength={100} value={eventDraft.reference} onChange={e=>setEventDraft(v=>({...v,reference:e.target.value}))}/></label>
      <label className="form-wide">ملاحظات<input value={eventDraft.notes} onChange={e=>setEventDraft(v=>({...v,notes:e.target.value}))}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy || !eventDraft.employee}><AdmIcon name="save" size={16} /> تسجيل الحركة التأمينية</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>الموظف</th><th>الحركة</th><th>الأجر التأميني</th><th>المرجع</th><th>ملاحظات</th></tr></thead><tbody>
      {events.map(row=><tr key={row.id}><td>{row.effective_date}</td><td>{row.employee_name || employeeMap.get(row.employee)?.full_name_ar || "—"}</td><td>{actionLabels[row.action]}</td><td>{row.insurance_wage_snapshot}</td><td>{row.reference || "—"}</td><td><DocumentAuditHistoryButton companyId={companyId} documentId={row.id} documentType="hr.employeeinsuranceevent" /> {row.notes || "—"}</td></tr>)}
    </tbody></table>{!events.length&&<div className="table-empty">لا توجد حركات تأمينية مسجلة.</div>}</div>
    <h3 style={{marginTop:24}}>مزايا الموظفين</h3>
    <form className="journal-form" onSubmit={submitBenefit}>
      <label>الموظف<select required value={benefitDraft.employee} onChange={e=>setBenefitDraft(v=>({...v,employee:e.target.value}))}><option value="">اختر الموظف</option>{employees.map(x=><option key={x.id} value={x.id}>{x.code} — {x.full_name_ar}</option>)}</select></label>
      <label>نوع الميزة<select value={benefitDraft.benefit_type} onChange={e=>setBenefitDraft(v=>({...v,benefit_type:e.target.value as HrEmployeeBenefit["benefit_type"]}))}>{Object.entries(benefitLabels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <label>اسم الميزة<input required maxLength={160} value={benefitDraft.name} onChange={e=>setBenefitDraft(v=>({...v,name:e.target.value}))}/></label>
      <label>مقدم الخدمة<input value={benefitDraft.provider} onChange={e=>setBenefitDraft(v=>({...v,provider:e.target.value}))}/></label>
      <label>رقم الوثيقة / البوليصة<input value={benefitDraft.policy_reference} onChange={e=>setBenefitDraft(v=>({...v,policy_reference:e.target.value}))}/></label>
      <label>سارية من<input required type="date" value={benefitDraft.effective_from} onChange={e=>setBenefitDraft(v=>({...v,effective_from:e.target.value}))}/></label>
      <label>سارية حتى<input type="date" min={benefitDraft.effective_from} value={benefitDraft.effective_to} onChange={e=>setBenefitDraft(v=>({...v,effective_to:e.target.value}))}/></label>
      <label>تكلفة الشركة شهريًا<input type="number" min="0" step="0.0001" value={benefitDraft.monthly_company_cost} onChange={e=>setBenefitDraft(v=>({...v,monthly_company_cost:e.target.value}))}/></label>
      <label>حصة الموظف شهريًا<input type="number" min="0" step="0.0001" value={benefitDraft.monthly_employee_share} onChange={e=>setBenefitDraft(v=>({...v,monthly_employee_share:e.target.value}))}/></label>
      <label className="form-wide">ملاحظات<input value={benefitDraft.notes} onChange={e=>setBenefitDraft(v=>({...v,notes:e.target.value}))}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy || !benefitDraft.employee}><AdmIcon name="add" size={16} /> إضافة ميزة</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>الميزة</th><th>مقدم الخدمة</th><th>الوثيقة</th><th>السريان</th><th>تكلفة الشركة</th><th>حصة الموظف</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>
      {benefits.map(row=><tr key={row.id}><td>{row.employee_name || employeeMap.get(row.employee)?.full_name_ar || "—"}</td><td>{benefitLabels[row.benefit_type]} — {row.name}</td><td>{row.provider || "—"}</td><td>{row.policy_reference || "—"}</td><td>{row.effective_from} — {row.effective_to || "مستمرة"}</td><td>{row.monthly_company_cost} {row.currency_code}</td><td>{row.monthly_employee_share} {row.currency_code}</td><td>{benefitStatus[row.status]}</td><td><DocumentAuditHistoryButton companyId={companyId} documentId={row.id} documentType="hr.employeebenefit" /> {row.status!=="ended"&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void endBenefit(row)}><AdmIcon name="disable" size={16} /> إنهاء</button>}</td></tr>)}
    </tbody></table>{!benefits.length&&<div className="table-empty">لا توجد مزايا مسجلة.</div>}</div>
    {busy&&<p className="form-hint" aria-live="polite">جارٍ حفظ البيانات…</p>}
  </section>;
}
