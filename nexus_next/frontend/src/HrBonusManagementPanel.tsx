import { useEffect, useMemo, useState, type FormEvent } from "react";
import AdmIcon from "./AdmIcon";
import { formatMoney } from "./formatters";
import { hrApi, type HrEmployee, type HrEmployeeBonusRun, type HrPayrollComponent } from "./api";

const statusLabels:Record<string,string> = {
  draft:"مسودة", calculated:"تم الاحتساب", approved:"معتمدة وتنتظر دورة المرتبات", included:"أدرجت في دورة المرتبات",
};
const methodLabels:Record<string,string> = {fixed:"مبلغ ثابت لكل موظف",percent_basic:"نسبة من الأساسي",per_day:"عدد أيام من اليومية"};
const csvSafe = (value:unknown) => {
  const raw=String(value??"");
  const safe=/^\s*[=+@-]/.test(raw)?"'"+raw:raw;
  return '"'+safe.replace(/"/g,'""')+'"';
};

export default function HrBonusManagementPanel({companyId,employees,canManage}:{companyId:number|null;employees:HrEmployee[];canManage:boolean}) {
  const [screen,setScreen]=useState<"definitions"|"calculation">("definitions");
  const [definitions,setDefinitions]=useState<HrPayrollComponent[]>([]);
  const [runs,setRuns]=useState<HrEmployeeBonusRun[]>([]);
  const [selectedRun,setSelectedRun]=useState<HrEmployeeBonusRun|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [definitionDraft,setDefinitionDraft]=useState({code:"",name_ar:"",method:"fixed" as "fixed"|"percent_basic"|"per_day",default_value:"",affects_taxable_base:false,affects_insurance_base:false,pay_during_unpaid_leave:false});
  const [runDraft,setRunDraft]=useState({component:"",effective_date:(()=>{const today=new Date();return `${today.getFullYear()}-${String(today.getMonth()+1).padStart(2,"0")}-${String(today.getDate()).padStart(2,"0")}`;})(),scope:"all" as "all"|"permanent"|"comprehensive_reward"|"temporary"|"department"|"selected",department:"",employee_ids:[] as number[],excluded_employee_ids:[] as number[]});
  const departments=useMemo(()=>{
    const values=new Map<number,string>();
    employees.forEach(employee=>{if(employee.department&&employee.department_name)values.set(employee.department,employee.department_name);});
    return Array.from(values.entries()).map(([id,name])=>({id,name})).sort((a,b)=>a.name.localeCompare(b.name,"ar"));
  },[employees]);

  async function load() {
    if(!companyId){setDefinitions([]);setRuns([]);return;}
    setBusy(true);setError("");
    try {
      const [components,nextRuns]=await Promise.all([hrApi.payrollComponents(companyId),hrApi.bonusRuns(companyId)]);
      setDefinitions(components.filter(item=>item.is_bonus));
      setRuns(nextRuns);
    } catch(reason) {setError(reason instanceof Error?reason.message:"تعذر تحميل تعريفات ودفعات المكافآت.");}
    finally {setBusy(false);}
  }
  useEffect(()=>{void load();},[companyId]);

  async function saveDefinition(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(!companyId||!canManage)return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createPayrollComponent({
        company:companyId,code:definitionDraft.code.trim(),name_ar:definitionDraft.name_ar.trim(),
        kind:"earning",method:definitionDraft.method,default_value:definitionDraft.default_value,
        affects_taxable_base:definitionDraft.affects_taxable_base,
        affects_insurance_base:definitionDraft.affects_insurance_base,
        pay_during_unpaid_leave:definitionDraft.pay_during_unpaid_leave,requires_approval:false,is_active:true,is_bonus:true,
        expense_account:null,payable_account:null,
      });
      setDefinitionDraft({code:"",name_ar:"",method:"fixed",default_value:"",affects_taxable_base:false,affects_insurance_base:false,pay_during_unpaid_leave:false});
      setNotice("تم حفظ تعريف المكافأة، ويمكن استخدامه في دفعات متعددة.");
      await load();
    } catch(reason) {setError(reason instanceof Error?reason.message:"تعذر حفظ تعريف المكافأة.");}
    finally {setBusy(false);}
  }

  async function calculateBonus(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(!companyId||!canManage||!runDraft.component)return;
    if(runDraft.scope==="department"&&!runDraft.department){setError("حدد القسم المستهدف.");return;}
    if(runDraft.scope==="selected"&&!runDraft.employee_ids.length){setError("حدد موظفًا واحدًا على الأقل.");return;}
    setBusy(true);setError("");setNotice("");setSelectedRun(null);
    try {
      const created=await hrApi.createBonusRun({
        company:companyId,component:Number(runDraft.component),effective_date:runDraft.effective_date,
        scope:runDraft.scope,department:runDraft.scope==="department"?Number(runDraft.department):null,
        employee_ids:runDraft.scope==="selected"?runDraft.employee_ids:[],
        excluded_employee_ids:runDraft.excluded_employee_ids,reason:"احتساب مكافأة جماعية من شاشة المكافآت",
      });
      const calculated=await hrApi.calculateBonusRun(created.id);
      setSelectedRun(calculated);
      setNotice("تم الاحتساب. راجع أسماء الموظفين والقيم قبل الاعتماد.");
      await load();
    } catch(reason) {setError(reason instanceof Error?reason.message:"تعذر احتساب المكافأة.");await load();}
    finally {setBusy(false);}
  }

  async function approveRun(run:HrEmployeeBonusRun) {
    if(!canManage)return;
    if(!window.confirm("اعتماد دفعة المكافأة؟ ستُدرج في دورة المرتبات التي تحتوي تاريخ الاستحقاق، ولن تُكرر في دورة أخرى."))return;
    setBusy(true);setError("");setNotice("");
    try {
      const approved=await hrApi.approveBonusRun(run.id);
      setSelectedRun(approved);setNotice("تم اعتماد دفعة المكافأة، وهي جاهزة للإدراج في دورة المرتبات.");
      await load();
    } catch(reason) {setError(reason instanceof Error?reason.message:"تعذر اعتماد دفعة المكافأة.");}
    finally {setBusy(false);}
  }

  function exportRun(run:HrEmployeeBonusRun) {
    const rows=[
      ["رقم الدفعة","تاريخ الاستحقاق","الموظف","القسم","العملة","الراتب الأساسي وقت الاحتساب","قيمة المكافأة","طريقة الحساب","الحالة"],
      ...run.lines.map(line=>[run.number,run.effective_date,`${line.employee_code} — ${line.employee_name}`,line.department,line.currency,line.basic_salary_snapshot,line.amount,methodLabels[definitions.find(item=>item.id===run.component)?.method||""]||"",statusLabels[run.status]||run.status]),
    ];
    const csv="\uFEFF"+rows.map(row=>row.map(csvSafe).join(",")).join("\r\n");
    const blob=new Blob([csv],{type:"text/csv;charset=utf-8"});
    const url=URL.createObjectURL(blob);const anchor=document.createElement("a");
    anchor.href=url;anchor.download=`bonus-${run.number}.csv`;anchor.click();URL.revokeObjectURL(url);
  }

  if(!companyId)return <div className="table-empty">اختر الشركة لإدارة المكافآت.</div>;
  return <section className="report-drilldown">
    <div className="section-heading"><div><h2>إدارة المكافآت</h2><p>تعريف المكافأة مرة واحدة، ثم استخدامها في دفعات احتساب مستقلة للموظفين.</p></div></div>
    <div className="hr-tabs" role="tablist" style={{display:"flex",gap:8,margin:"16px 0"}}>
      <button type="button" className={screen==="definitions"?"primary-button":"subtle-button"} onClick={()=>setScreen("definitions")}>تعريف المكافآت</button>
      <button type="button" className={screen==="calculation"?"primary-button":"subtle-button"} onClick={()=>setScreen("calculation")}>احتساب المكافآت</button>
    </div>
    {error&&<p className="form-error" role="alert">{error}</p>}
    {notice&&<p className="form-success" role="status">{notice}</p>}
    {screen==="definitions"&&<>
      <div className="section-heading"><div><h3>تعريفات محفوظة</h3><p>المبلغ الثابت يُحسب لكل موظف، والنسبة أو الأيام تُحسب من راتبه الأساسي الساري في تاريخ الاستحقاق.</p></div><span className="module-count">{definitions.length} تعريف</span></div>
      {canManage&&<form className="form-grid" onSubmit={saveDefinition}>
        <label>كود المكافأة<input required maxLength={32} value={definitionDraft.code} onChange={e=>setDefinitionDraft(old=>({...old,code:e.target.value.toUpperCase()}))}/></label>
        <label>اسم المكافأة<input required maxLength={160} value={definitionDraft.name_ar} onChange={e=>setDefinitionDraft(old=>({...old,name_ar:e.target.value}))}/></label>
        <label>طريقة الحساب<select value={definitionDraft.method} onChange={e=>setDefinitionDraft(old=>({...old,method:e.target.value as typeof old.method}))}><option value="fixed">مبلغ ثابت لكل موظف</option><option value="percent_basic">نسبة من الراتب الأساسي</option><option value="per_day">عدد أيام من اليومية</option></select></label>
        <label>{definitionDraft.method==="fixed"?"المبلغ لكل موظف":definitionDraft.method==="percent_basic"?"النسبة المئوية %":"عدد الأيام"}<input required type="number" min="0.0001" step="0.0001" value={definitionDraft.default_value} onChange={e=>setDefinitionDraft(old=>({...old,default_value:e.target.value}))}/></label>
        <label className="checkbox-filter"><input type="checkbox" checked={definitionDraft.affects_taxable_base} onChange={e=>setDefinitionDraft(old=>({...old,affects_taxable_base:e.target.checked}))}/> تدخل في وعاء ضريبة المرتبات</label>
        <label className="checkbox-filter"><input type="checkbox" checked={definitionDraft.affects_insurance_base} onChange={e=>setDefinitionDraft(old=>({...old,affects_insurance_base:e.target.checked}))}/> تدخل في وعاء التأمينات</label>
        <label className="checkbox-filter"><input type="checkbox" checked={definitionDraft.pay_during_unpaid_leave} onChange={e=>setDefinitionDraft(old=>({...old,pay_during_unpaid_leave:e.target.checked}))}/> تستمر أثناء الإجازة بدون مرتب</label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="save" size={16}/> حفظ تعريف المكافأة</button></div>
      </form>}
      <div className="data-table-wrap"><table><thead><tr><th>الكود</th><th>اسم المكافأة</th><th>طريقة الحساب</th><th>القيمة الافتراضية</th><th>ضريبية</th><th>تأمينية</th><th>تصرف أثناء الإجازة بدون مرتب</th><th>الحالة</th></tr></thead><tbody>
        {definitions.map(item=><tr key={item.id}><td>{item.code}</td><td>{item.name_ar}</td><td>{methodLabels[item.method]||item.method}</td><td>{item.method==="fixed"?formatMoney(item.default_value):item.method==="percent_basic"?`${item.default_value}%`:`${item.default_value} يوم`}</td><td>{item.affects_taxable_base?"نعم":"لا"}</td><td>{item.affects_insurance_base?"نعم":"لا"}</td><td>{item.pay_during_unpaid_leave?"نعم":"لا"}</td><td>{item.is_active?"نشطة":"موقوفة"}</td></tr>)}
      </tbody></table>{!definitions.length&&<div className="table-empty">لا توجد تعريفات مكافآت محفوظة.</div>}</div>
    </>}
    {screen==="calculation"&&<>
      <div className="section-heading"><div><h3>دفعة مكافأة جديدة</h3><p>اختر التعريف والمستفيدين ثم اضغط احتساب لمراجعة المبلغ لكل موظف قبل الاعتماد.</p></div></div>
      {canManage&&<form className="form-grid" onSubmit={calculateBonus}>
        <label>اسم المكافأة<select required value={runDraft.component} onChange={e=>setRunDraft(old=>({...old,component:e.target.value}))}><option value="">اختر تعريف المكافأة</option>{definitions.filter(item=>item.is_active).map(item=><option key={item.id} value={item.id}>{item.name_ar} — {methodLabels[item.method]||item.method}</option>)}</select></label>
        <label>تاريخ الاستحقاق<input required type="date" value={runDraft.effective_date} onChange={e=>setRunDraft(old=>({...old,effective_date:e.target.value}))}/></label>
        <label>المستفيدون<select value={runDraft.scope} onChange={e=>setRunDraft(old=>({...old,scope:e.target.value as typeof old.scope,department:"",employee_ids:[],excluded_employee_ids:[]}))}><option value="all">كل الموظفين</option><option value="permanent">المثبتون فقط</option><option value="comprehensive_reward">المكافأة الشاملة</option><option value="temporary">المؤقتون فقط</option><option value="department">قسم محدد</option><option value="selected">موظفون محددون</option></select></label>
        {runDraft.scope==="department"&&<label>القسم<select required value={runDraft.department} onChange={e=>setRunDraft(old=>({...old,department:e.target.value}))}><option value="">اختر القسم</option>{departments.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
        {runDraft.scope==="selected"&&<label className="form-wide">الموظفون المستهدفون<select multiple size={6} value={runDraft.employee_ids.map(String)} onChange={e=>setRunDraft(old=>({...old,employee_ids:Array.from(e.target.selectedOptions).map(option=>Number(option.value))}))}>{employees.map(item=><option key={item.id} value={item.id}>{item.code} — {item.full_name_ar}</option>)}</select></label>}
        {runDraft.scope!=="selected"&&<label className="form-wide">استثناء موظفين (اختياري)<select multiple size={4} value={runDraft.excluded_employee_ids.map(String)} onChange={e=>setRunDraft(old=>({...old,excluded_employee_ids:Array.from(e.target.selectedOptions).map(option=>Number(option.value))}))}>{employees.map(item=><option key={item.id} value={item.id}>{item.code} — {item.full_name_ar}</option>)}</select></label>}
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!definitions.some(item=>String(item.id)===runDraft.component&&item.is_active)}><AdmIcon name="reports" size={16}/> {busy?"جارٍ الاحتساب…":"احتساب المكافأة"}</button></div>
      </form>}
      {selectedRun&&<section className="report-drilldown" style={{marginTop:22}}>
        <div className="section-heading"><div><h3>معاينة الدفعة {selectedRun.number}</h3><p>{selectedRun.component_name} · تاريخ الاستحقاق {selectedRun.effective_date} · {selectedRun.lines.length} موظف</p></div>
          <div className="report-actions"><button type="button" className="subtle-button" onClick={()=>exportRun(selectedRun)}><AdmIcon name="export" size={16}/> تصدير CSV</button>{selectedRun.status==="calculated"&&canManage&&<button type="button" className="primary-button" disabled={busy} onClick={()=>void approveRun(selectedRun)}>اعتماد المكافأة</button>}</div>
        </div>
        <div className="metrics-grid report-metrics">{Object.entries(selectedRun.lines.reduce<Record<string,number>>((acc,line)=>({...acc,[line.currency]:(acc[line.currency]||0)+Number(line.amount)}),{})).map(([currency,total])=><article className="metric-card" key={currency}><div className="metric-top">إجمالي المكافآت — {currency}</div><strong className="metric-value">{formatMoney(total)}</strong></article>)}</div>
        <div className="data-table-wrap"><table><thead><tr><th>كود الموظف</th><th>الموظف</th><th>القسم</th><th>العملة</th><th>الأساسي وقت الاحتساب</th><th>المكافأة</th><th>أساس الحساب</th></tr></thead><tbody>
          {selectedRun.lines.map(line=><tr key={line.id}><td>{line.employee_code}</td><td>{line.employee_name}</td><td>{line.department||"—"}</td><td>{line.currency}</td><td>{formatMoney(line.basic_salary_snapshot)}</td><td><strong>{formatMoney(line.amount)}</strong></td><td>{methodLabels[String(line.calculation.method)]||String(line.calculation.method||"—")} · {Object.entries(line.calculation).filter(([key])=>key!=="method").map(([key,value])=>`${key}: ${String(value)}`).join(" · ")}</td></tr>)}
        </tbody></table></div>
        <p className="asset-report-note">الحالة: {selectedRun.payroll_cycle?`مرتبطة بدورة المرتبات #${selectedRun.payroll_cycle}`:(statusLabels[selectedRun.status]||selectedRun.status)}. المكافأة المعتمدة تُدرج مرة واحدة في دورة المرتبات التي تشمل تاريخ الاستحقاق. إذا كانت الدورة قد احتُسبت قبل اعتماد المكافأة، أعد احتساب الدورة قبل مراجعتها. لا تُضاف المكافأة مباشرة إلى رصيد أو قيد تاريخي.</p>
      </section>}
      <div className="section-heading" style={{marginTop:24}}><div><h3>سجل دفعات المكافآت</h3><p>كل دفعة محفوظة برقم مستقل وبأسماء المستفيدين والقيم التي تم احتسابها.</p></div><span className="module-count">{runs.length} دفعة</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>رقم الدفعة</th><th>المكافأة</th><th>تاريخ الاستحقاق</th><th>عدد المستفيدين</th><th>الحالة</th><th>التفاصيل</th></tr></thead><tbody>
        {runs.map(run=><tr key={run.id}><td>{run.number}</td><td>{run.component_name}</td><td>{run.effective_date}</td><td>{run.lines.length}</td><td>{run.payroll_cycle?`دورة #${run.payroll_cycle}`:(statusLabels[run.status]||run.status)}</td><td><button type="button" className="text-action-button" onClick={()=>setSelectedRun(run)}>عرض الدفعة</button>{run.status==="calculated"&&canManage&&<button type="button" className="text-action-button" disabled={busy} onClick={()=>void approveRun(run)}>اعتماد</button>}</td></tr>)}
      </tbody></table>{!runs.length&&<div className="table-empty">لا توجد دفعات مكافآت مسجلة.</div>}</div>
    </>}
    <div className="report-actions" style={{marginTop:16}}><button type="button" className="subtle-button" disabled={busy} onClick={()=>void load()}><AdmIcon name="refresh" size={16}/> تحديث البيانات</button></div>
  </section>;
}
