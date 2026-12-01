import AdmIcon from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";
import { useEffect, useState, type FormEvent } from "react";
import { accrualApi, api, type Account, type AccrualKind, type AccrualSchedule, type Branch, type CostCenter, type FiscalYear, type Journal } from "./api";

const kindLabels: Record<AccrualKind,string> = {
  prepaid_expense: "مصروفات مقدمة",
  deferred_revenue: "إيرادات مقدمة",
  accrued_expense: "مصروفات مستحقة",
  accrued_revenue: "إيرادات مستحقة",
};
const statusLabels: Record<string,string> = { draft:"مسودة", approved:"معتمدة", completed:"مكتملة", cancelled:"ملغاة" };
const natureRules: Record<AccrualKind,{debit:string;credit:string}> = {
  prepaid_expense:{debit:"expense",credit:"asset"},
  deferred_revenue:{debit:"liability",credit:"revenue"},
  accrued_expense:{debit:"expense",credit:"liability"},
  accrued_revenue:{debit:"asset",credit:"revenue"},
};
const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
};

export default function AccrualsPanel({companyId}:{companyId:number|null}) {
  const [items,setItems] = useState<AccrualSchedule[]>([]);
  const [accounts,setAccounts] = useState<Account[]>([]);
  const [branches,setBranches] = useState<Branch[]>([]);
  const [years,setYears] = useState<FiscalYear[]>([]);
  const [centers,setCenters] = useState<CostCenter[]>([]);
  const [journals,setJournals] = useState<Journal[]>([]);
  const [sourceJournal,setSourceJournal] = useState("");
  const [kind,setKind] = useState<AccrualKind>("prepaid_expense");
  const [description,setDescription] = useState("");
  const [startDate,setStartDate] = useState(today());
  const [endDate,setEndDate] = useState(today());
  const [amount,setAmount] = useState("");
  const [branch,setBranch] = useState("");
  const [year,setYear] = useState("");
  const [debit,setDebit] = useState("");
  const [credit,setCredit] = useState("");
  const [costCenter,setCostCenter] = useState("");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");

  const load = async () => {
    if (!companyId) { setItems([]); return; }
    const [s,a,b,y,c,sixth] = await Promise.all([
      accrualApi.list(companyId), api.accounts(companyId), api.branches(companyId),
      api.fiscalYears(companyId), api.allCostCenters(companyId), api.journals(companyId,null,""),
    ]);
    setItems(s); setAccounts(a.filter(x=>x.is_active && !x.is_group && x.allow_posting));
    setBranches(b); setYears(y.filter(x=>x.status==="open")); setCenters(c.filter(x=>x.is_active));
    setJournals(sixth.results.filter(x=>x.status==="posted"));
    setBranch(old=>old || String(b[0]?.id || ""));
    setYear(old=>old || String(y.find(x=>x.status==="open")?.id || ""));
  };
  useEffect(()=>{ setItems([]); setError(""); setNotice(""); void load().catch(e=>setError(e instanceof Error?e.message:"تعذر تحميل التسويات.")); },[companyId]);

  const eligible = (nature:string) => accounts.filter(a=>a.nature===nature);
  const submit = async (event:FormEvent) => {
    event.preventDefault();
    if (!companyId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await accrualApi.create({
        company:companyId, branch:Number(branch), fiscal_year:Number(year), kind,
        description:description.trim(), start_date:startDate, end_date:endDate,
        total_amount:amount, debit_account:Number(debit), credit_account:Number(credit),
        cost_center:costCenter?Number(costCenter):null,
        source_journal:sourceJournal?Number(sourceJournal):null,
      });
      setDescription(""); setAmount(""); setNotice("تم إنشاء جدول التسوية كمسودة. لن يُنشأ أي قيد قبل الاعتماد والترحيل.");
      await load();
    } catch(e) { setError(e instanceof Error?e.message:"تعذر إنشاء التسوية."); }
    finally { setBusy(false); }
  };
  const approve = async (item:AccrualSchedule) => {
    setBusy(true); setError(""); setNotice("");
    try { await accrualApi.approve(item.id); setNotice("تم اعتماد التسوية."); await load(); }
    catch(e) { setError(e instanceof Error?e.message:"تعذر اعتماد التسوية."); }
    finally { setBusy(false); }
  };
  const post = async (item:AccrualSchedule, installment:number) => {
    if (!window.confirm("سيتم إنشاء قيد يومية وترحيله للفترة المحددة. هل تريد المتابعة؟")) return;
    setBusy(true); setError(""); setNotice("");
    try { await accrualApi.postInstallment(item.id,installment); setNotice("تم ترحيل الاستحقاق."); await load(); }
    catch(e) { setError(e instanceof Error?e.message:"تعذر ترحيل الاستحقاق."); }
    finally { setBusy(false); }
  };

  if (!companyId) return <section className="work-panel"><div className="empty-state">اختر الشركة أولًا لإدارة التسويات الدورية.</div></section>;
  return <section className="work-panel">
    <div className="work-panel-head"><div><h2>التسويات الدورية والاستحقاقات</h2><p>المصروفات والإيرادات المقدمة والمستحقة، مع إنشاء قيد مستقل لكل فترة بعد الاعتماد.</p></div><span className="coming-soon">{items.length.toLocaleString("ar-EG")} تسوية</span></div>
    <form className="journal-form" onSubmit={submit}>
      <label>نوع التسوية<select value={kind} onChange={e=>{const v=e.target.value as AccrualKind;setKind(v);setDebit("");setCredit("");}}>
        {Object.entries(kindLabels).map(([v,l])=><option key={v} value={v}>{l}</option>)}
      </select></label>
      <label>الفرع<select required value={branch} onChange={e=>{setBranch(e.target.value);setSourceJournal("");}}><option value="">اختر الفرع</option>{branches.map(b=><option key={b.id} value={b.id}>{b.code} - {b.name_ar}</option>)}</select></label>
      <label>السنة المالية<select required value={year} onChange={e=>setYear(e.target.value)}><option value="">اختر سنة مفتوحة</option>{years.map(y=><option key={y.id} value={y.id}>{y.name}</option>)}</select></label>
      <label>تاريخ البداية<input required type="date" value={startDate} onChange={e=>{const value=e.target.value;setStartDate(value);const matching=years.find(y=>y.start_date<=value && y.end_date>=value);if(matching)setYear(String(matching.id));}} /></label>
      <label>تاريخ النهاية<input required type="date" min={startDate} value={endDate} onChange={e=>setEndDate(e.target.value)} /></label>
      <label>إجمالي المبلغ<input required type="number" min="0.0001" step="0.0001" value={amount} onChange={e=>setAmount(e.target.value)} /></label>
      <label className="form-wide">البيان<input required maxLength={300} value={description} onChange={e=>setDescription(e.target.value)} placeholder="مثال: إيجار مدفوع مقدمًا" /></label>
      <label>الحساب المدين<select required value={debit} onChange={e=>setDebit(e.target.value)}><option value="">اختر حسابًا تفصيليًا</option>{eligible(natureRules[kind].debit).map(a=><option key={a.id} value={a.id}>{a.code} - {a.name_ar}</option>)}</select></label>
      <label>الحساب الدائن<select required value={credit} onChange={e=>setCredit(e.target.value)}><option value="">اختر حسابًا تفصيليًا</option>{eligible(natureRules[kind].credit).map(a=><option key={a.id} value={a.id}>{a.code} - {a.name_ar}</option>)}</select></label>
      <label>مركز التكلفة (اختياري)<select value={costCenter} onChange={e=>setCostCenter(e.target.value)}><option value="">بدون مركز تكلفة</option>{centers.map(c=><option key={c.id} value={c.id}>{c.code} - {c.name_ar}</option>)}</select></label>
      <label>القيد الأصلي (اختياري)<select value={sourceJournal} onChange={e=>setSourceJournal(e.target.value)}><option value="">بدون ربط بقيد أصلي</option>{journals.filter(j=>j.branch===Number(branch)).map(j=><option key={j.id} value={j.id}>{j.entry_number} - {j.entry_date} - {j.description}</option>)}</select></label>
      <div className="form-actions form-wide"><button className="primary-button" type="submit" disabled={busy || !branch || !year || !debit || !credit}>{busy?"جارٍ الحفظ…":<><AdmIcon name="save" size={16} /> إنشاء جدول التسوية</>}</button></div>
    </form>
    {error && <div className="error-banner">{error}</div>}{notice && <div className="success-banner">{notice}</div>}
    <div className="data-table-wrap"><table><thead><tr><th>النوع</th><th>البيان</th><th>الفترة</th><th>المبلغ</th><th>الحساب المدين</th><th>الحساب الدائن</th><th>الحالة</th><th>إجراء</th></tr></thead>
      <tbody>{items.map(item=><tr key={item.id}><td>{kindLabels[item.kind]}</td><td>{item.description}<div className="table-secondary-text">{item.branch_name}</div></td><td>{item.start_date} — {item.end_date}</td><td>{Number(item.total_amount).toLocaleString("ar-EG",{maximumFractionDigits:4})}</td><td>{item.debit_account_code} - {item.debit_account_name}</td><td>{item.credit_account_code} - {item.credit_account_name}</td><td><span className={`status-pill ${item.status}`}>{statusLabels[item.status]}</span></td><td><div className="table-actions">{item.status==="draft"?<button className="subtle-button" disabled={busy} onClick={()=>void approve(item)}><AdmIcon name="check" size={16} /> اعتماد</button>:item.status==="approved"?<span className="table-secondary-text">راجع الاستحقاقات بالأسفل</span>: "—"}<DocumentAuditHistoryButton companyId={companyId} documentId={item.id} documentType="accounting.accrualschedule" /></div></td></tr>)}</tbody>
    </table></div>
    {items.map(item=><section className="activity-panel" key={item.id}><div className="activity-title"><div><h3>{item.description}</h3><p>الاستحقاقات المجدولة — {kindLabels[item.kind]}</p></div></div>
      <div className="data-table-wrap"><table><thead><tr><th>الفترة</th><th>المبلغ</th><th>رقم القيد</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>
        {item.installments.map(inst=><tr key={inst.id}><td>{inst.period_start} — {inst.period_end}<div className="table-secondary-text">السنة المالية: {inst.fiscal_year_name}</div></td><td>{Number(inst.amount).toLocaleString("ar-EG",{maximumFractionDigits:4})}</td><td>{inst.journal_number || "—"}</td><td>{inst.journal_entry?"مرحّل":item.status==="approved"?"مستحق":"بانتظار الاعتماد"}</td><td>{inst.journal_entry || item.status!=="approved"?"—":<button className="subtle-button" disabled={busy} onClick={()=>void post(item,inst.id)}><AdmIcon name="check" size={16} /> ترحيل الاستحقاق</button>}</td></tr>)}
      </tbody></table></div></section>)}
  </section>;
}
