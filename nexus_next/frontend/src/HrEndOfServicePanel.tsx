import { useEffect, useState, type FormEvent } from "react";
import { formatMoney } from "./formatters";
import AdmIcon from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";
import {
  hrApi,
  type Account,
  type HrEmployee,
  type HrEndOfServiceRule,
  type HrEndOfServiceSettlement,
  type TreasuryAccount,
} from "./api";

const statusLabels: Record<HrEndOfServiceSettlement["status"], string> = {
  draft: "مسودة", pending: "بانتظار الاعتماد", approved: "معتمدة",
  rejected: "مرفوضة", paid: "تم الصرف",
};

export default function HrEndOfServicePanel({
  companyId, employees, accounts, treasuryAccounts,
}: {
  companyId: number | null;
  employees: HrEmployee[];
  accounts: Account[];
  treasuryAccounts: TreasuryAccount[];
}) {
  const today = new Date().toISOString().slice(0, 10);
  const [rules, setRules] = useState<HrEndOfServiceRule[]>([]);
  const [settlements, setSettlements] = useState<HrEndOfServiceSettlement[]>([]);
  const [ruleDraft, setRuleDraft] = useState({name:"قاعدة نهاية الخدمة",effective_from:today,effective_to:"",monthly_multiplier:"1",max_service_months:"20"});
  const [draft, setDraft] = useState({employee:"",rule_set:"",service_end_date:"",reason:"",additional_entitlements:"0",deductions:"0",notes:""});
  const [treasuryAccount, setTreasuryAccount] = useState("");
  const [expenseAccount, setExpenseAccount] = useState("");
  const [payableAccount, setPayableAccount] = useState("");
  const [transactionDate, setTransactionDate] = useState("");
  const [custodyNotes, setCustodyNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const exitedEmployees = employees.filter(e => e.status === "resigned" || e.status === "retired");
  const expenseAccounts = accounts.filter(x => x.nature === "expense" && x.is_active && !x.is_group && x.allow_posting);
  const payableAccounts = accounts.filter(x => x.nature === "liability" && x.is_active && !x.is_group && x.allow_posting);

  async function load() {
    if (!companyId) { setRules([]); setSettlements([]); return; }
    const [ruleRows, settlementRows] = await Promise.all([
      hrApi.endOfServiceRules(companyId), hrApi.endOfServiceSettlements(companyId),
    ]);
    setRules(ruleRows); setSettlements(settlementRows);
  }

  useEffect(() => {
    let active = true;
    if (!companyId) { setRules([]); setSettlements([]); return () => { active = false; }; }
    Promise.all([hrApi.endOfServiceRules(companyId), hrApi.endOfServiceSettlements(companyId)])
      .then(([ruleRows, settlementRows]) => { if (active) { setRules(ruleRows); setSettlements(settlementRows); } })
      .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "تعذر تحميل تسويات نهاية الخدمة."); });
    return () => { active = false; };
  }, [companyId]);

  async function run(action: () => Promise<unknown>, success: string): Promise<boolean> {
    setBusy(true); setError(""); setNotice("");
    try { await action(); await load(); setNotice(success); return true; }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ الإجراء."); return false; }
    finally { setBusy(false); }
  }

  async function submitRule(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!companyId) return;
    const saved = await run(() => hrApi.createEndOfServiceRule({
      company: companyId, name: ruleDraft.name.trim(), effective_from: ruleDraft.effective_from,
      effective_to: ruleDraft.effective_to || null, monthly_multiplier: ruleDraft.monthly_multiplier,
      max_service_months: Number(ruleDraft.max_service_months), is_active: true,
    }), "تم حفظ إصدار قاعدة نهاية الخدمة.");
    if (saved) setRuleDraft(old => ({...old,name:"قاعدة نهاية الخدمة",effective_to:""}));
  }

  async function clearCustody(id: number) {
    if (!custodyNotes.trim()) { setError("اكتب نتيجة مراجعة العهدة والأصول والمستندات أولًا."); return; }
    const ok = await run(() => hrApi.clearEndOfServiceCustody(id, custodyNotes.trim()), "تم توثيق إخلاء العهدة بواسطة المستخدم الحالي.");
    if (ok) setCustodyNotes("");
  }

  async function paySettlement(id: number) {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await hrApi.payEndOfServiceSettlement(id, {
        treasury_account: Number(treasuryAccount), expense_account: Number(expenseAccount),
        payable_account: Number(payableAccount),
        ...(transactionDate ? {transaction_date: transactionDate} : {}),
      });
      await load();
      setNotice(result.approval_pending
        ? (result.detail || "تم إعداد سند الصرف وينتظر الاعتماد المالي.")
        : "تم صرف التسوية وترحيل سند الخزينة بنجاح.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر تنفيذ صرف التسوية.");
    } finally {
      setBusy(false);
    }
  }

  async function submitSettlement(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.employee || !draft.rule_set) return;
    const saved = await run(() => hrApi.createEndOfServiceSettlement({
      employee: Number(draft.employee), rule_set: Number(draft.rule_set),
      service_end_date: draft.service_end_date, reason: draft.reason.trim(),
      additional_entitlements: draft.additional_entitlements, deductions: draft.deductions, notes: draft.notes,
    }), "تم إنشاء مسودة التسوية بالحسابات التاريخية للراتب ومدة الخدمة.");
    if (saved) setDraft({employee:"",rule_set:"",service_end_date:"",reason:"",additional_entitlements:"0",deductions:"0",notes:""});
  }

  if (!companyId) return <div className="table-empty">اختر الشركة لإدارة تسويات نهاية الخدمة.</div>;

  return <section className="report-drilldown">
    <div className="section-heading"><div><h2>تسويات نهاية الخدمة</h2><p>قاعدة مؤرخة، مدة خدمة مكتملة، حد أقصى للأشهر، واعتماد منفصل قبل الصرف.</p></div><span className="module-count">{settlements.length} تسوية</span></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {notice && <p className="form-success" role="status">{notice}</p>}
    <h3>قواعد الاحتساب</h3>
    <form className="journal-form" onSubmit={submitRule}>
      <label>اسم القاعدة<input required maxLength={120} value={ruleDraft.name} onChange={e=>setRuleDraft({...ruleDraft,name:e.target.value})}/></label>
      <label>سارية من<input required type="date" value={ruleDraft.effective_from} onChange={e=>setRuleDraft({...ruleDraft,effective_from:e.target.value})}/></label>
      <label>سارية حتى<input type="date" min={ruleDraft.effective_from} value={ruleDraft.effective_to} onChange={e=>setRuleDraft({...ruleDraft,effective_to:e.target.value})}/></label>
      <label>معامل الأجر الشهري<input required type="number" min="0.0001" step="0.0001" value={ruleDraft.monthly_multiplier} onChange={e=>setRuleDraft({...ruleDraft,monthly_multiplier:e.target.value})}/></label>
      <label>الحد الأقصى لأشهر الخدمة<input required type="number" min="1" max="20" step="1" value={ruleDraft.max_service_months} onChange={e=>setRuleDraft({...ruleDraft,max_service_months:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="save" size={16} /> حفظ إصدار القاعدة</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>القاعدة</th><th>السريان</th><th>المعامل</th><th>الحد الأقصى</th><th>الحالة</th></tr></thead><tbody>
      {rules.map(r=><tr key={r.id}><td>{r.name}</td><td>{r.effective_from} — {r.effective_to || "مستمرة"}</td><td>{r.monthly_multiplier}</td><td>{r.max_service_months}</td><td>{r.is_active?"نشطة":"موقوفة"}</td></tr>)}
    </tbody></table>{!rules.length&&<div className="table-empty">لا توجد قواعد مسجلة بعد.</div>}</div>

    <h3 style={{marginTop:24}}>إنشاء تسوية لموظف انتهت خدمته</h3>
    <form className="journal-form" onSubmit={submitSettlement}>
      <label>الموظف<select required value={draft.employee} onChange={e=>{const employee=exitedEmployees.find(x=>x.id===Number(e.target.value));setDraft({...draft,employee:e.target.value,service_end_date:employee ? (employee.status === "retired" ? employee.pension_date || "" : employee.termination_date || "") : ""});}}><option value="">اختر موظفًا مستقيلًا أو متقاعدًا</option>{exitedEmployees.map(e=><option key={e.id} value={e.id}>{e.code} — {e.full_name_ar} ({e.status==="retired"?"متقاعد":"مستقيل"})</option>)}</select></label>
      <label>قاعدة الاحتساب<select required value={draft.rule_set} onChange={e=>setDraft({...draft,rule_set:e.target.value})}><option value="">اختر القاعدة السارية</option>{rules.filter(r=>r.is_active).map(r=><option key={r.id} value={r.id}>{r.name} · {r.effective_from}</option>)}</select></label>
      <label>تاريخ آخر يوم عمل<input required type="date" value={draft.service_end_date} onChange={e=>setDraft({...draft,service_end_date:e.target.value})}/></label>
      <label>استحقاقات إضافية<input type="number" min="0" step="0.0001" value={draft.additional_entitlements} onChange={e=>setDraft({...draft,additional_entitlements:e.target.value})}/></label>
      <label>خصومات أخرى غير السلف<input type="number" min="0" step="0.0001" value={draft.deductions} onChange={e=>setDraft({...draft,deductions:e.target.value})}/></label>
      <label className="form-wide">سبب انتهاء الخدمة<input required value={draft.reason} onChange={e=>setDraft({...draft,reason:e.target.value})}/></label>
      <label className="form-wide">ملاحظات<input value={draft.notes} onChange={e=>setDraft({...draft,notes:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy || !rules.some(r=>r.is_active) || !exitedEmployees.length}><AdmIcon name="add" size={16} /> إنشاء مسودة التسوية</button></div>
    </form>
    <p className="asset-report-note">الاستحقاق الأساسي = الراتب الأساسي × أشهر الخدمة المحتسبة × المعامل. يُضاف مقابل رصيد الإجازة السنوية المتاح وفق مقسم اليوم في قواعد المرتبات، وتُخصم أرصدة السلف السارية تلقائيًا. عند بدء الإجراء المحاسبي يُرحّل قيد المصروف مقابل التزام مستحقات الموظف، وتُقاص السلف من حسابات الذمم الأصلية، ثم يسدد سند الخزينة صافي الالتزام. يجب اختيار حساب مصروف وحساب التزام وخزينة صحيحة؛ ولا يُسمح بتغييرها بعد إنشاء القيد.</p>

    <h3 style={{marginTop:24}}>سجل التسويات ودورة الاعتماد والصرف</h3>
    <label>نتيجة مراجعة العهدة والأصول والمستندات<input value={custodyNotes} onChange={e=>setCustodyNotes(e.target.value)} placeholder="مثال: تم تسليم اللابتوب والبطاقة والمستندات ولا توجد عهد مفتوحة"/></label>
    <p className="asset-report-note">لا يمكن تأكيد إخلاء العهدة إذا ظل أي أصل ثابت نشط مسجلًا باسم الموظف. انقل العهدة أولًا من شاشة الأصول بمستند حركة معتمد، ثم وثّق مراجعة المستندات والعهد الأخرى هنا قبل إرسال التسوية للاعتماد.</p>
    <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>مدة الخدمة</th><th>الأشهر المحتسبة</th><th>الأساسي</th><th>الاستحقاق الأساسي</th><th>أيام الإجازة المتبقية</th><th>مقابل الإجازة</th><th>رصيد السلف</th><th>إضافي يدوي</th><th>خصومات يدوية</th><th>الصافي</th><th>إخلاء العهدة</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>
      {settlements.map(s=><tr key={s.id}><td>{s.employee_name}</td><td>{s.service_months} شهر</td><td>{s.eligible_months}</td><td>{formatMoney(s.basic_salary_snapshot)}</td><td>{formatMoney(s.base_entitlement)}</td><td>{s.leave_balance_days_snapshot}</td><td>{formatMoney(s.leave_cash_snapshot)}</td><td>{formatMoney(s.outstanding_loans_snapshot)}</td><td>{formatMoney(s.additional_entitlements)}</td><td>{formatMoney(s.deductions)}</td><td><strong>{formatMoney(s.net_amount)} {s.currency_code}</strong></td><td>{s.custody_cleared?"تم الإخلاء":"لم يتم"}{s.custody_cleared&&s.custody_clearance_notes&&<div className="table-subtitle">{s.custody_clearance_notes}</div>}</td><td>{statusLabels[s.status]}</td><td><div className="form-actions"><DocumentAuditHistoryButton companyId={companyId} documentId={s.id} documentType="hr.endofservicesettlement" />
        {s.status==="draft"&&!s.custody_cleared&&<button type="button" className="subtle-button" disabled={busy||!custodyNotes.trim()} onClick={()=>void clearCustody(s.id)}><AdmIcon name="check" size={16} /> تأكيد إخلاء العهدة</button>}
        {s.status==="draft"&&s.custody_cleared&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.endOfServiceAction(s.id,"submit"),"تم إرسال التسوية للاعتماد.")}><AdmIcon name="export" size={16} /> إرسال للاعتماد</button>}
        {s.status==="pending"&&<><button type="button" className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.endOfServiceAction(s.id,"approve"),"تم اعتماد التسوية.")}><AdmIcon name="check" size={16} /> اعتماد</button><button type="button" className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.endOfServiceAction(s.id,"reject"),"تم رفض التسوية.")}><AdmIcon name="close" size={16} /> رفض</button></>}
        {s.status==="approved"&&<button type="button" className="primary-button" disabled={busy || !treasuryAccount || !expenseAccount || !payableAccount} onClick={()=>void paySettlement(s.id)}><AdmIcon name="treasury" size={16} /> إثبات الاستحقاق وسداد التسوية</button>}
        {s.status==="paid"&&"تم الصرف"}
      </div></td></tr>)}
    </tbody></table>{!settlements.length&&<div className="table-empty">لا توجد تسويات حتى الآن.</div>}</div>
    <div className="journal-form" style={{marginTop:16}}>
      <label>الخزينة / البنك للصرف<select value={treasuryAccount} onChange={e=>setTreasuryAccount(e.target.value)}><option value="">اختر حساب خزينة</option>{treasuryAccounts.filter(x=>x.is_active).map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar} ({x.currency_code})</option>)}</select></label>
      <label>حساب مصروف نهاية الخدمة<select value={expenseAccount} onChange={e=>setExpenseAccount(e.target.value)}><option value="">اختر حساب المصروف</option>{expenseAccounts.map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
      <label>حساب التزام مستحقات نهاية الخدمة<select value={payableAccount} onChange={e=>setPayableAccount(e.target.value)}><option value="">اختر حساب الالتزام</option>{payableAccounts.map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
      <label>تاريخ الإثبات والصرف (اختياري، ويُثبت بعد إنشاء القيد)<input type="date" value={transactionDate} onChange={e=>setTransactionDate(e.target.value)} /></label>
    </div>
  </section>;
}
