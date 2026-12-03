import AdmIcon from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";
import { useEffect, useState, type FormEvent } from "react";
import {
  hrApi,
  type HrEmployee,
  type HrEmployeeFamilyMember,
  type HrEmployeeContract,
  type HrEmploymentEvent,
  type CompanyMembership,
} from "./api";

export default function HrEmployeeProfilePanel({
  employees,
  baseCurrencyId,
  membershipRole,
}: {
  employees: HrEmployee[];
  baseCurrencyId?: number;
  membershipRole?: CompanyMembership["role"] | null;
}) {
  const canEditFamily = ["admin", "accountant", "hr_manager", "hr_officer"].includes(membershipRole || "");
  const canEditContract = ["admin", "accountant", "hr_manager", "hr_officer"].includes(membershipRole || "");
  const canEditEvents = ["admin", "hr_manager"].includes(membershipRole || "");
  const canViewContractSalary = ["admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor", "employee"].includes(membershipRole || "");
  const canViewCompensation = ["admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor", "employee"].includes(membershipRole || "");
  const [employeeId, setEmployeeId] = useState("");
  const [family, setFamily] = useState<HrEmployeeFamilyMember[]>([]);
  const [contracts, setContracts] = useState<HrEmployeeContract[]>([]);
  const [events, setEvents] = useState<HrEmploymentEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [familyDraft, setFamilyDraft] = useState({
    full_name: "", relation: "spouse" as HrEmployeeFamilyMember["relation"],
    national_id: "", birth_date: "", is_dependent: false, phone: "", notes: "",
  });
  const [contractDraft, setContractDraft] = useState({
    reference: "", contract_type: "fixed" as HrEmployeeContract["contract_type"],
    start_date: new Date().toISOString().slice(0, 10), end_date: "",
    basic_salary_snapshot: "", document_name: "", document_reference: "", notes: "",
  });
  const [eventDraft, setEventDraft] = useState({
    event_type: "status_change" as HrEmploymentEvent["event_type"],
    effective_date: new Date().toISOString().slice(0, 10), new_status: "", reason: "",
  });

  const selected = employees.find((employee) => employee.id === Number(employeeId));

  async function reloadProfile(id: number) {
    const [familyRows, contractRows, eventRows] = await Promise.all([
      hrApi.employeeFamily(id), hrApi.employeeContracts(id), hrApi.employmentEvents(id),
    ]);
    setFamily(familyRows);
    setContracts(contractRows);
    setEvents(eventRows);
  }

  useEffect(() => {
    let active = true;
    if (!employeeId) {
      setFamily([]); setContracts([]); setEvents([]);
      return () => { active = false; };
    }
    setBusy(true);
    setError("");
    Promise.all([
      hrApi.employeeFamily(Number(employeeId)),
      hrApi.employeeContracts(Number(employeeId)),
      hrApi.employmentEvents(Number(employeeId)),
    ]).then(([familyRows, contractRows, eventRows]) => {
      if (!active) return;
      setFamily(familyRows); setContracts(contractRows); setEvents(eventRows);
    }).catch((err: unknown) => {
      if (active) setError(err instanceof Error ? err.message : "تعذر تحميل ملف الموظف.");
    }).finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [employeeId]);

  async function submitFamily(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await hrApi.createEmployeeFamilyMember({
        ...familyDraft, employee: selected.id, birth_date: familyDraft.birth_date || null,
      });
      setFamilyDraft({ full_name: "", relation: "spouse", national_id: "", birth_date: "", is_dependent: false, phone: "", notes: "" });
      await reloadProfile(selected.id);
      setNotice("تمت إضافة فرد الأسرة إلى ملف الموظف.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ بيانات الأسرة.");
    } finally { setBusy(false); }
  }

  async function submitContract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || !baseCurrencyId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await hrApi.createEmployeeContract({
        ...contractDraft, employee: selected.id, currency: baseCurrencyId,
        end_date: contractDraft.end_date || null,
      });
      setContractDraft({ reference: "", contract_type: "fixed", start_date: new Date().toISOString().slice(0, 10), end_date: "", basic_salary_snapshot: "", document_name: "", document_reference: "", notes: "" });
      await reloadProfile(selected.id);
      setNotice("تم حفظ نسخة العقد في سجل الموظف.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ العقد.");
    } finally { setBusy(false); }
  }

  async function submitEvent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await hrApi.createEmploymentEvent({
        ...eventDraft, employee: selected.id, reason: eventDraft.reason.trim(),
        new_status: eventDraft.new_status || "",
      });
      setEventDraft({ event_type: "status_change", effective_date: new Date().toISOString().slice(0, 10), new_status: "", reason: "" });
      await reloadProfile(selected.id);
      setNotice("تمت إضافة الحركة إلى التاريخ الوظيفي.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر تسجيل الحركة الوظيفية.");
    } finally { setBusy(false); }
  }

  const relationLabels: Record<HrEmployeeFamilyMember["relation"], string> = {
    spouse: "زوج/زوجة", son: "ابن", daughter: "ابنة", father: "والد", mother: "والدة", other: "أخرى",
  };
  const eventLabels: Record<HrEmploymentEvent["event_type"], string> = {
    hired: "تعيين", transfer: "نقل", promotion: "ترقية", status_change: "تغيير حالة",
    contract_change: "تغيير عقد", resigned: "استقالة", retired: "إحالة للمعاش", terminated: "إنهاء خدمة",
  };

  return <section className="hr-employee-profile">
    <div className="section-heading"><div><h2>الملف الوظيفي المتكامل</h2><p>الأسرة والعقود والتاريخ الوظيفي في ملف مركزي واحد.</p></div></div>
    <div className="form-grid">
      <label>اختر الموظف
        <select required value={employeeId} onChange={(event) => setEmployeeId(event.target.value)}>
          <option value="">اختر موظفًا لعرض ملفه</option>
          {employees.map((employee) => <option key={employee.id} value={employee.id}>{employee.code} — {employee.full_name_ar}</option>)}
        </select>
      </label>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="form-success" role="status">{notice}</p>}
    {!selected && <div className="table-empty">اختر موظفًا لعرض بيانات أسرته وعقوده وحركاته الوظيفية.</div>}
    {selected && <>
      <div className="access-overview-grid" aria-label="ملخص بيانات الموظف">
        <div className="access-overview-card"><div className="access-overview-copy"><span>اسم الموظف</span><strong>{selected.full_name_ar}</strong></div></div>
        <div className="access-overview-card"><div className="access-overview-copy"><span>الرقم الوظيفي</span><strong>{selected.code}</strong></div></div>
        <div className="access-overview-card"><div className="access-overview-copy"><span>حالة التأمينات</span><strong>{selected.is_insured ? "خاضع للتأمينات" : "غير خاضع للتأمينات"}</strong></div></div>
        {canViewCompensation && selected.is_insured && <div className="access-overview-card"><div className="access-overview-copy"><span>الأجر التأميني</span><strong>{Number(selected.insurance_wage || 0).toLocaleString("ar-EG", {maximumFractionDigits: 2})} {selected.currency_code}</strong></div></div>}
      </div>
      <div className="section-heading"><div><h3>بيانات الأسرة والمعالون</h3><p>الأرقام القومية محفوظة مشفرة وتخضع لصلاحيات الاطلاع.</p></div><span className="module-count">{family.length} فرد</span></div>
      {canEditFamily && (
      <form className="form-grid" onSubmit={submitFamily}>
        <label>اسم فرد الأسرة<input required maxLength={180} value={familyDraft.full_name} onChange={(e) => setFamilyDraft({ ...familyDraft, full_name: e.target.value })}/></label>
        <label>صلة القرابة<select value={familyDraft.relation} onChange={(e) => setFamilyDraft({ ...familyDraft, relation: e.target.value as HrEmployeeFamilyMember["relation"] })}>{Object.entries(relationLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label>الرقم القومي / الهوية<input inputMode="numeric" maxLength={32} value={familyDraft.national_id} onChange={(e) => setFamilyDraft({ ...familyDraft, national_id: e.target.value })}/></label>
        <label>تاريخ الميلاد<input type="date" value={familyDraft.birth_date} onChange={(e) => setFamilyDraft({ ...familyDraft, birth_date: e.target.value })}/></label>
        <label>رقم الهاتف<input value={familyDraft.phone} onChange={(e) => setFamilyDraft({ ...familyDraft, phone: e.target.value })}/></label>
        <label className="checkbox-filter"><input type="checkbox" checked={familyDraft.is_dependent} onChange={(e) => setFamilyDraft({ ...familyDraft, is_dependent: e.target.checked })}/> من المعالين</label>
        <label className="form-wide">ملاحظات<input value={familyDraft.notes} onChange={(e) => setFamilyDraft({ ...familyDraft, notes: e.target.value })}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="add" size={16} /> إضافة فرد الأسرة</button></div>
      </form>
      )}
      <div className="data-table-wrap"><table><thead><tr><th>الاسم</th><th>صلة القرابة</th><th>تاريخ الميلاد</th><th>معال</th><th>الهاتف</th></tr></thead><tbody>
        {family.map((member) => <tr key={member.id}><td>{member.full_name}</td><td>{relationLabels[member.relation]}</td><td>{member.birth_date || "—"}</td><td>{member.is_dependent ? "نعم" : "لا"}</td><td>{member.phone || "—"}</td></tr>)}
      </tbody></table>{!family.length && <div className="table-empty">لا توجد بيانات أسرة مسجلة.</div>}</div>

      <div className="section-heading"><div><h3>العقود وملحقاتها</h3><p>كل عقد يحفظ كنسخة مستقلة مع راتب العملة وتاريخ السريان.</p></div><span className="module-count">{contracts.length} عقد</span></div>
      {canEditContract && (
      <form className="form-grid" onSubmit={submitContract}>
        <label>رقم / مرجع العقد<input required maxLength={50} value={contractDraft.reference} onChange={(e) => setContractDraft({ ...contractDraft, reference: e.target.value })}/></label>
        <label>نوع العقد<select value={contractDraft.contract_type} onChange={(e) => setContractDraft({ ...contractDraft, contract_type: e.target.value as HrEmployeeContract["contract_type"] })}><option value="permanent">دائم</option><option value="fixed">محدد المدة</option><option value="temporary">مؤقت</option><option value="part_time">دوام جزئي</option></select></label>
        <label>تاريخ البداية<input required type="date" value={contractDraft.start_date} onChange={(e) => setContractDraft({ ...contractDraft, start_date: e.target.value })}/></label>
        <label>تاريخ النهاية<input type="date" value={contractDraft.end_date} onChange={(e) => setContractDraft({ ...contractDraft, end_date: e.target.value })}/></label>
        {canViewContractSalary && <label>الراتب الأساسي بالعقد<input required type="number" min="0" step="0.01" value={contractDraft.basic_salary_snapshot} onChange={(e) => setContractDraft({ ...contractDraft, basic_salary_snapshot: e.target.value })}/></label>}
        <label>اسم ملف العقد<input value={contractDraft.document_name} onChange={(e) => setContractDraft({ ...contractDraft, document_name: e.target.value })}/></label>
        <label className="form-wide">مرجع المستند (اختياري)<input value={contractDraft.document_reference} onChange={(e) => setContractDraft({ ...contractDraft, document_reference: e.target.value })}/></label>
        <label className="form-wide">ملاحظات<input value={contractDraft.notes} onChange={(e) => setContractDraft({ ...contractDraft, notes: e.target.value })}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy || !baseCurrencyId}><AdmIcon name="save" size={16} /> حفظ نسخة العقد</button></div>
      </form>
      )}
      <div className="data-table-wrap"><table><thead><tr><th>المرجع</th><th>النوع</th><th>الفترة</th>{canViewContractSalary && <th>الراتب</th>}<th>الحالة</th><th>المستند</th><th>أنشأ العقد</th><th>وقت الإنشاء</th></tr></thead><tbody>
        {contracts.map((contract) => <tr key={contract.id}><td>{contract.reference}</td><td>{contract.contract_type}</td><td>{contract.start_date} — {contract.end_date || "مفتوح"}</td>{canViewContractSalary && <td>{contract.basic_salary_snapshot}</td>}<td>{contract.status}</td><td>{contract.document_name || contract.document_reference || "—"}</td><td><DocumentAuditHistoryButton companyId={selected.company} documentId={contract.id} documentType="hr.employeecontract" /> {contract.created_by_name || "غير مسجل في السجل القديم"}</td><td>{contract.created_at ? new Date(contract.created_at).toLocaleString("ar-EG") : "—"}</td></tr>)}
      </tbody></table>{!contracts.length && <div className="table-empty">لا توجد عقود مسجلة.</div>}</div>

      <div className="section-heading"><div><h3>التاريخ الوظيفي</h3><p>سجل زمني لا يسمح بتعديل أو حذف الحركات بعد تسجيلها.</p></div><span className="module-count">{events.length} حركة</span></div>
      {canEditEvents && (
      <form className="form-grid" onSubmit={submitEvent}>
        <label>نوع الحركة<select value={eventDraft.event_type} onChange={(e) => setEventDraft({ ...eventDraft, event_type: e.target.value as HrEmploymentEvent["event_type"] })}>{Object.entries(eventLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label>تاريخ السريان<input required type="date" value={eventDraft.effective_date} onChange={(e) => setEventDraft({ ...eventDraft, effective_date: e.target.value })}/></label>
        <label>الحالة الجديدة (إن وجدت)<select value={eventDraft.new_status} onChange={(e) => setEventDraft({ ...eventDraft, new_status: e.target.value })}><option value="">بدون تغيير</option><option value="active">نشط</option><option value="leave">إجازة</option><option value="unpaid_leave">إجازة بدون راتب</option><option value="suspended">موقوف</option><option value="resigned">مستقيل</option><option value="retired">متقاعد</option></select></label>
        <label className="form-wide">سبب الحركة<input required value={eventDraft.reason} onChange={(e) => setEventDraft({ ...eventDraft, reason: e.target.value })}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="save" size={16} /> تسجيل الحركة الوظيفية</button></div>
      </form>
      )}
      <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>الحركة</th><th>الحالة الجديدة</th><th>السبب</th><th>سجل الحركة</th></tr></thead><tbody>
        {events.map((row) => <tr key={row.id}><td>{row.effective_date}</td><td>{eventLabels[row.event_type]}</td><td>{row.new_status || "—"}</td><td>{row.reason}</td><td><DocumentAuditHistoryButton companyId={selected.company} documentId={row.id} documentType="hr.employeeemploymentevent" /> {row.created_by_name || "غير مسجل في السجل القديم"}{row.created_at ? " · " + new Date(row.created_at).toLocaleString("ar-EG") : ""}</td></tr>)}
      </tbody></table>{!events.length && <div className="table-empty">لا يوجد تاريخ وظيفي مسجل.</div>}</div>
    </>}
    {busy && <p className="form-hint" aria-live="polite">جارٍ حفظ أو تحميل بيانات الملف…</p>}
  </section>;
}
