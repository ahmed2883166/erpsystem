import { useEffect, useMemo, useState, type FormEvent } from "react";
import { hrApi, type Branch, type HrDepartment, type HrPosition, type HrRecruitmentRequest, type HrRecruitmentCandidate, type HrRecruitmentOffer, type HrRecruitmentInterview, type HrJobGrade } from "./api";
import AdmIcon from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";

const requestStatus: Record<string,string> = {draft:"مسودة",pending:"بانتظار الاعتماد",approved:"معتمد",rejected:"مرفوض",closed:"مغلق"};
const stageLabel: Record<string,string> = {applied:"تقديم",screening:"فرز أولي",interview:"مقابلة",offer:"عرض وظيفي",hired:"تم التعيين",rejected:"مرفوض",withdrawn:"انسحب"};
const stageTransitions: Record<string,string[]> = {applied:["screening","rejected","withdrawn"],screening:["interview","rejected","withdrawn"],interview:["rejected","withdrawn"]};
const offerStatus: Record<string,string> = {draft:"مسودة",sent:"مرسل",accepted:"مقبول",declined:"مرفوض",expired:"منتهي"};

export default function HrRecruitmentPanel({companyId,baseCurrencyId,branches}:{companyId:number;baseCurrencyId?:number;branches:Branch[]}) {
  const [departments,setDepartments] = useState<HrDepartment[]>([]);
  const [grades,setGrades] = useState<HrJobGrade[]>([]);
  const [positions,setPositions] = useState<HrPosition[]>([]);
  const [requests,setRequests] = useState<HrRecruitmentRequest[]>([]);
  const [candidates,setCandidates] = useState<HrRecruitmentCandidate[]>([]);
  const [offers,setOffers] = useState<HrRecruitmentOffer[]>([]);
  const [interviews,setInterviews] = useState<HrRecruitmentInterview[]>([]);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [departmentDraft,setDepartmentDraft] = useState({code:"",name_ar:"",branch:"",parent:""});
  const [gradeDraft,setGradeDraft] = useState({code:"",name_ar:"",min_salary:"",max_salary:"",description:""});
  const [positionDraft,setPositionDraft] = useState({code:"",name_ar:"",department:"",grade:"",job_level:"",description:"",approved_headcount:"0"});
  const [requestDraft,setRequestDraft] = useState({branch:"",position:"",headcount:"1",justification:"",target_date:""});
  const [candidateDraft,setCandidateDraft] = useState({request:"",full_name:"",email:"",phone:"",source:"",cv_reference:"",notes:""});
  const [interviewDraft,setInterviewDraft] = useState({candidate:"",scheduled_at:"",result:"scheduled" as "scheduled"|"passed"|"failed"|"on_hold",score:"",feedback:""});
  const [offerDraft,setOfferDraft] = useState({candidate:"",salary:"",contract_type:"fixed" as "permanent"|"fixed"|"temporary"|"part_time",proposed_start_date:new Date().toISOString().slice(0,10),contract_end_date:"",expires_on:"",notes:""});
  const positionMap = useMemo(()=>new Map(positions.map(p=>[p.id,p])),[positions]);
  const candidateMap = useMemo(()=>new Map(candidates.map(c=>[c.id,c])),[candidates]);

  async function load() {
    const [structure,requestRows,candidateRows,offerRows,interviewRows] = await Promise.all([
      hrApi.recruitmentStructure(companyId),hrApi.recruitmentRequests(companyId),hrApi.recruitmentCandidates(companyId),hrApi.recruitmentOffers(companyId),hrApi.recruitmentInterviews(companyId),
    ]);
    setDepartments(structure[0]); setPositions(structure[1]); setGrades(structure[2]); setRequests(requestRows); setCandidates(candidateRows); setOffers(offerRows); setInterviews(interviewRows);
  }
  useEffect(()=>{let active=true; setBusy(true); setError(""); Promise.all([
    hrApi.recruitmentStructure(companyId),hrApi.recruitmentRequests(companyId),hrApi.recruitmentCandidates(companyId),hrApi.recruitmentOffers(companyId),hrApi.recruitmentInterviews(companyId),
  ]).then(([structure,requestRows,candidateRows,offerRows,interviewRows])=>{if(!active)return;setDepartments(structure[0]);setPositions(structure[1]);setGrades(structure[2]);setRequests(requestRows);setCandidates(candidateRows);setOffers(offerRows);setInterviews(interviewRows);})
    .catch((reason:unknown)=>{if(active)setError(reason instanceof Error?reason.message:"تعذر تحميل بيانات الهيكل والتوظيف.");})
    .finally(()=>{if(active)setBusy(false);});return()=>{active=false;};},[companyId]);

  async function run(action:()=>Promise<unknown>,success:string):Promise<boolean> {
    setBusy(true);setError("");setNotice("");
    try {await action();await load();setNotice(success);return true;}
    catch(reason){setError(reason instanceof Error?reason.message:"تعذر تنفيذ العملية.");return false;}
    finally{setBusy(false);}
  }
  async function submitGrade(e:FormEvent<HTMLFormElement>){e.preventDefault();if(await run(()=>hrApi.createHrJobGrade({company:companyId,code:gradeDraft.code.trim(),name_ar:gradeDraft.name_ar.trim(),min_salary:gradeDraft.min_salary||null,max_salary:gradeDraft.max_salary||null,description:gradeDraft.description,is_active:true}),"تم إنشاء الدرجة الوظيفية."))setGradeDraft({code:"",name_ar:"",min_salary:"",max_salary:"",description:""});}
  async function submitDepartment(e:FormEvent<HTMLFormElement>){e.preventDefault();if(await run(()=>hrApi.createHrDepartment({company:companyId,code:departmentDraft.code.trim(),name_ar:departmentDraft.name_ar.trim(),branch:departmentDraft.branch?Number(departmentDraft.branch):null,parent:departmentDraft.parent?Number(departmentDraft.parent):null,is_active:true}),"تم إنشاء الإدارة."))setDepartmentDraft({code:"",name_ar:"",branch:"",parent:""});}
  async function submitPosition(e:FormEvent<HTMLFormElement>){e.preventDefault();if(await run(()=>hrApi.createHrPosition({company:companyId,code:positionDraft.code.trim(),name_ar:positionDraft.name_ar.trim(),department:positionDraft.department?Number(positionDraft.department):null,grade:positionDraft.grade?Number(positionDraft.grade):null,job_level:positionDraft.job_level,description:positionDraft.description,approved_headcount:Number(positionDraft.approved_headcount),is_active:true}),"تم إنشاء المسمى الوظيفي وتحديد طاقته المعتمدة."))setPositionDraft({code:"",name_ar:"",department:"",grade:"",job_level:"",description:"",approved_headcount:"0"});}
  async function submitRequest(e:FormEvent<HTMLFormElement>){e.preventDefault();if(await run(()=>hrApi.createRecruitmentRequest({company:companyId,branch:Number(requestDraft.branch),position:Number(requestDraft.position),department:positionMap.get(Number(requestDraft.position))?.department??null,headcount:Number(requestDraft.headcount),justification:requestDraft.justification,target_date:requestDraft.target_date||null}),"تم إنشاء طلب الاحتياج كمسودة."))setRequestDraft({branch:"",position:"",headcount:"1",justification:"",target_date:""});}
  async function submitCandidate(e:FormEvent<HTMLFormElement>){e.preventDefault();if(await run(()=>hrApi.createRecruitmentCandidate({...candidateDraft,request:Number(candidateDraft.request)}),"تم تسجيل المرشح في طلب التوظيف."))setCandidateDraft({request:"",full_name:"",email:"",phone:"",source:"",cv_reference:"",notes:""});}
  async function submitInterview(e:FormEvent<HTMLFormElement>){e.preventDefault();if(await run(()=>hrApi.createRecruitmentInterview({...interviewDraft,candidate:Number(interviewDraft.candidate),score:interviewDraft.score===""?null:interviewDraft.score,scheduled_at:new Date(interviewDraft.scheduled_at).toISOString()}),"تم تسجيل المقابلة."))setInterviewDraft({candidate:"",scheduled_at:"",result:"scheduled",score:"",feedback:""});}
  async function submitOffer(e:FormEvent<HTMLFormElement>){e.preventDefault();if(!baseCurrencyId)return;if(await run(()=>hrApi.createRecruitmentOffer({...offerDraft,candidate:Number(offerDraft.candidate),currency:baseCurrencyId,contract_end_date:offerDraft.contract_end_date||null,expires_on:offerDraft.expires_on||null}),"تم إصدار مسودة العرض الوظيفي."))setOfferDraft({candidate:"",salary:"",contract_type:"fixed",proposed_start_date:new Date().toISOString().slice(0,10),contract_end_date:"",expires_on:"",notes:""});}

  return <section className="hr-recruitment-panel">
    <div className="section-heading"><div><h2>الهيكل التنظيمي والتوظيف</h2><p>الإدارات والمسميات والدرجات والطاقة المعتمدة، ثم طلب الاحتياج والمرشحون والمقابلات والعروض.</p></div><button type="button" className="subtle-button" onClick={()=>void run(load,"تم تحديث البيانات.")} disabled={busy}><AdmIcon name="refresh" size={16} /> تحديث</button></div>
    {error&&<p className="form-error" role="alert">{error}</p>}{notice&&<p className="form-success" role="status">{notice}</p>}
    <div className="section-heading"><div><h3>الإدارات والأقسام</h3><p>تُربط الإدارة بالشركة ويمكن تخصيصها لفرع.</p></div></div>
    <form className="form-grid" onSubmit={submitDepartment}>
      <label>كود الإدارة<input required maxLength={30} value={departmentDraft.code} onChange={e=>setDepartmentDraft({...departmentDraft,code:e.target.value})}/></label>
      <label>اسم الإدارة<input required maxLength={160} value={departmentDraft.name_ar} onChange={e=>setDepartmentDraft({...departmentDraft,name_ar:e.target.value})}/></label>
      <label>الفرع (اختياري)<select value={departmentDraft.branch} onChange={e=>setDepartmentDraft({...departmentDraft,branch:e.target.value})}><option value="">كل الفروع</option>{branches.map(b=><option key={b.id} value={b.id}>{b.name_ar}</option>)}</select></label>
      <label>الإدارة الأعلى (اختياري)<select value={departmentDraft.parent} onChange={e=>setDepartmentDraft({...departmentDraft,parent:e.target.value})}><option value="">بدون إدارة أعلى</option>{departments.map(d=><option key={d.id} value={d.id}>{d.name_ar}</option>)}</select></label>
      <div className="form-actions"><button className="primary-button" disabled={busy}><AdmIcon name="add" size={16} /> إضافة إدارة</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>الكود</th><th>الإدارة / القسم</th><th>الإدارة الأعلى</th><th>الفرع</th></tr></thead><tbody>{departments.map(d=><tr key={d.id}><td>{d.code}</td><td>{d.name_ar}</td><td>{departments.find(p=>p.id===d.parent)?.name_ar||"—"}</td><td>{branches.find(b=>b.id===d.branch)?.name_ar||"كل الفروع"}</td></tr>)}</tbody></table>{!departments.length&&<div className="table-empty">لا توجد إدارات مسجلة.</div>}</div>

    <div className="section-heading"><div><h3>الدرجات الوظيفية</h3><p>درجات قابلة لإعادة الاستخدام مع نطاقات رواتب إرشادية، دون فرض راتب تلقائي على الموظف.</p></div></div>
    <form className="form-grid" onSubmit={submitGrade}>
      <label>كود الدرجة<input required maxLength={30} value={gradeDraft.code} onChange={e=>setGradeDraft({...gradeDraft,code:e.target.value})}/></label>
      <label>اسم الدرجة<input required maxLength={120} value={gradeDraft.name_ar} onChange={e=>setGradeDraft({...gradeDraft,name_ar:e.target.value})}/></label>
      <label>حد الراتب الأدنى<input type="number" min="0" step="0.0001" value={gradeDraft.min_salary} onChange={e=>setGradeDraft({...gradeDraft,min_salary:e.target.value})}/></label>
      <label>حد الراتب الأعلى<input type="number" min="0" step="0.0001" value={gradeDraft.max_salary} onChange={e=>setGradeDraft({...gradeDraft,max_salary:e.target.value})}/></label>
      <label className="form-wide">الوصف<input value={gradeDraft.description} onChange={e=>setGradeDraft({...gradeDraft,description:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="add" size={16} /> إضافة درجة</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>الكود</th><th>الدرجة</th><th>الحد الأدنى</th><th>الحد الأعلى</th></tr></thead><tbody>{grades.map(g=><tr key={g.id}><td>{g.code}</td><td>{g.name_ar}</td><td>{g.min_salary||"—"}</td><td>{g.max_salary||"—"}</td></tr>)}</tbody></table>{!grades.length&&<div className="table-empty">لا توجد درجات وظيفية مسجلة.</div>}</div>
    <div className="section-heading"><div><h3>المسميات والدرجات الوظيفية</h3><p>العدد المعتمد يُقارن بعدد الموظفين النشطين لإظهار الشواغر.</p></div></div>
    <form className="form-grid" onSubmit={submitPosition}>
      <label>كود الوظيفة<input required maxLength={30} value={positionDraft.code} onChange={e=>setPositionDraft({...positionDraft,code:e.target.value})}/></label>
      <label>المسمى الوظيفي<input required maxLength={160} value={positionDraft.name_ar} onChange={e=>setPositionDraft({...positionDraft,name_ar:e.target.value})}/></label>
      <label>الإدارة<select value={positionDraft.department} onChange={e=>setPositionDraft({...positionDraft,department:e.target.value})}><option value="">بدون إدارة</option>{departments.map(d=><option key={d.id} value={d.id}>{d.name_ar}</option>)}</select></label>
      <label>الدرجة الوظيفية<select value={positionDraft.grade} onChange={e=>setPositionDraft({...positionDraft,grade:e.target.value})}><option value="">بدون درجة محددة</option>{grades.map(g=><option key={g.id} value={g.id}>{g.code} — {g.name_ar}</option>)}</select></label>
      <label>الدرجة / المستوى<input value={positionDraft.job_level} onChange={e=>setPositionDraft({...positionDraft,job_level:e.target.value})}/></label>
      <label>العدد المعتمد<input required type="number" min="0" step="1" value={positionDraft.approved_headcount} onChange={e=>setPositionDraft({...positionDraft,approved_headcount:e.target.value})}/></label>
      <label className="form-wide">الوصف الوظيفي<textarea rows={2} value={positionDraft.description} onChange={e=>setPositionDraft({...positionDraft,description:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="add" size={16} /> إضافة مسمى وظيفي</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>الكود</th><th>المسمى</th><th>الإدارة</th><th>الدرجة</th><th>المستوى</th><th>المعتمد</th><th>النشط</th><th>الشواغر</th></tr></thead><tbody>{positions.map(p=><tr key={p.id}><td>{p.code}</td><td>{p.name_ar}</td><td>{departments.find(d=>d.id===p.department)?.name_ar||"—"}</td><td>{grades.find(g=>g.id===p.grade)?.name_ar||"—"}</td><td>{p.job_level||"—"}</td><td>{p.approved_headcount}</td><td>{p.active_employee_count}</td><td><strong>{p.vacancies}</strong></td></tr>)}</tbody></table>{!positions.length&&<div className="table-empty">لا توجد مسميات وظيفية مسجلة.</div>}</div>

    <div className="section-heading"><div><h3>طلبات الاحتياج والتعيين</h3><p>الطلب يبدأ مسودة، ثم يرسل للاعتماد؛ لا يمكن استقبال مرشحين قبل الاعتماد.</p></div></div>
    <form className="form-grid" onSubmit={submitRequest}>
      <label>الفرع<select required value={requestDraft.branch} onChange={e=>setRequestDraft({...requestDraft,branch:e.target.value})}><option value="">اختر الفرع</option>{branches.map(b=><option key={b.id} value={b.id}>{b.name_ar}</option>)}</select></label>
      <label>المسمى المطلوب<select required value={requestDraft.position} onChange={e=>setRequestDraft({...requestDraft,position:e.target.value})}><option value="">اختر الوظيفة</option>{positions.map(p=><option key={p.id} value={p.id}>{p.code} — {p.name_ar} (شاغر: {p.vacancies})</option>)}</select></label>
      <label>عدد المطلوب تعيينهم<input required type="number" min="1" step="1" value={requestDraft.headcount} onChange={e=>setRequestDraft({...requestDraft,headcount:e.target.value})}/></label>
      <label>التاريخ المستهدف<input type="date" value={requestDraft.target_date} onChange={e=>setRequestDraft({...requestDraft,target_date:e.target.value})}/></label>
      <label className="form-wide">سبب الاحتياج ومبرراته<textarea required rows={2} value={requestDraft.justification} onChange={e=>setRequestDraft({...requestDraft,justification:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!positions.length}><AdmIcon name="save" size={16} /> حفظ طلب الاحتياج</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>رقم</th><th>الفرع</th><th>المسمى</th><th>العدد</th><th>الحالة</th><th>أنشأ الطلب</th><th>اعتمده</th><th>وقت الاعتماد</th><th>الإجراء</th></tr></thead><tbody>{requests.map(r=><tr key={r.id}><td>{r.id}</td><td>{branches.find(b=>b.id===r.branch)?.name_ar||"—"}</td><td>{positionMap.get(r.position)?.name_ar||"—"}</td><td>{r.headcount}</td><td>{requestStatus[r.status]}</td><td>{r.requested_by_name || "غير مسجل في السجل القديم"}</td><td>{r.approved_by_name || (r.status === "pending" || r.status === "draft" ? "لم يعتمد بعد" : "غير مسجل في السجل القديم")}</td><td>{r.approved_at ? new Date(r.approved_at).toLocaleString("ar-EG") : "—"}</td><td><div className="table-actions"><DocumentAuditHistoryButton companyId={companyId} documentId={r.id} documentType="hr.recruitmentrequest" />{r.status==="draft"&&<button className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentRequestAction(r.id,"submit"),"تم إرسال الطلب للاعتماد.")}><AdmIcon name="export" size={16} /> إرسال</button>}{r.status==="pending"&&<><button className="primary-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentRequestAction(r.id,"approve"),"تم اعتماد الطلب.")}><AdmIcon name="check" size={16} /> اعتماد</button><button className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentRequestAction(r.id,"reject"),"تم رفض الطلب.")}><AdmIcon name="close" size={16} /> رفض</button></>}{r.status==="approved"&&<button className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentRequestAction(r.id,"close"),"تم إغلاق الطلب.")}><AdmIcon name="close" size={16} /> إغلاق</button>}</div></td></tr>)}</tbody></table>{!requests.length&&<div className="table-empty">لا توجد طلبات احتياج بعد.</div>}</div>

    <div className="section-heading"><div><h3>المرشحون والمقابلات</h3><p>تسجيل المرشحين ومتابعة الفرز والمقابلات. الطلبات غير المعتمدة لا تظهر للاختيار.</p></div></div>
    <form className="form-grid" onSubmit={submitCandidate}>
      <label>طلب التوظيف<select required value={candidateDraft.request} onChange={e=>setCandidateDraft({...candidateDraft,request:e.target.value})}><option value="">اختر طلبًا معتمدًا</option>{requests.filter(r=>r.status==="approved").map(r=><option key={r.id} value={r.id}>طلب #{r.id} — {positionMap.get(r.position)?.name_ar}</option>)}</select></label>
      <label>اسم المرشح<input required maxLength={180} value={candidateDraft.full_name} onChange={e=>setCandidateDraft({...candidateDraft,full_name:e.target.value})}/></label>
      <label>البريد الإلكتروني<input type="email" value={candidateDraft.email} onChange={e=>setCandidateDraft({...candidateDraft,email:e.target.value})}/></label>
      <label>الهاتف<input value={candidateDraft.phone} onChange={e=>setCandidateDraft({...candidateDraft,phone:e.target.value})}/></label>
      <label>مصدر الترشيح<input value={candidateDraft.source} onChange={e=>setCandidateDraft({...candidateDraft,source:e.target.value})}/></label>
      <label>مرجع السيرة الذاتية<input value={candidateDraft.cv_reference} onChange={e=>setCandidateDraft({...candidateDraft,cv_reference:e.target.value})}/></label>
      <label className="form-wide">ملاحظات<input value={candidateDraft.notes} onChange={e=>setCandidateDraft({...candidateDraft,notes:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!requests.some(r=>r.status==="approved")}><AdmIcon name="add" size={16} /> تسجيل المرشح</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>المرشح</th><th>طلب</th><th>الهاتف</th><th>المرحلة</th><th>تحديث المرحلة</th></tr></thead><tbody>{candidates.map(c=><tr key={c.id}><td>{c.full_name}</td><td>#{c.request}</td><td>{c.phone||"—"}</td><td>{stageLabel[c.stage]}</td><td><select value={c.stage} disabled={busy||!stageTransitions[c.stage]?.length} onChange={e=>void run(()=>hrApi.advanceRecruitmentCandidate(c.id,e.target.value as HrRecruitmentCandidate["stage"]),"تم تحديث مرحلة المرشح.")}><option value={c.stage}>{stageLabel[c.stage]}</option>{(stageTransitions[c.stage]||[]).map(v=><option key={v} value={v}>{stageLabel[v]}</option>)}</select></td></tr>)}</tbody></table>{!candidates.length&&<div className="table-empty">لا يوجد مرشحون مسجلون.</div>}</div>

    <div className="section-heading"><div><h3>المقابلات والعروض الوظيفية</h3><p>العرض المالي يستخدم العملة الأساسية للشركة، ولا ينشئ موظفًا أو راتبًا تلقائيًا قبل قبول العرض واستكمال إجراءات التعيين.</p></div></div>
    <form className="form-grid" onSubmit={submitInterview}>
      <label>المرشح<select required value={interviewDraft.candidate} onChange={e=>setInterviewDraft({...interviewDraft,candidate:e.target.value})}><option value="">اختر المرشح</option>{candidates.filter(c=>["screening","interview"].includes(c.stage)).map(c=><option key={c.id} value={c.id}>{c.full_name}</option>)}</select></label>
      <label>موعد المقابلة<input required type="datetime-local" value={interviewDraft.scheduled_at} onChange={e=>setInterviewDraft({...interviewDraft,scheduled_at:e.target.value})}/></label>
      <label>درجة المقابلة من 100<input type="number" min="0" max="100" step="0.01" value={interviewDraft.score} onChange={e=>setInterviewDraft({...interviewDraft,score:e.target.value})}/></label>
      <label>النتيجة<select value={interviewDraft.result} onChange={e=>setInterviewDraft({...interviewDraft,result:e.target.value as typeof interviewDraft.result})}><option value="scheduled">مجدولة</option><option value="passed">اجتاز</option><option value="failed">لم يجتز</option><option value="on_hold">معلق</option></select></label>
      <label className="form-wide">تقييم المقابلة<textarea rows={2} value={interviewDraft.feedback} onChange={e=>setInterviewDraft({...interviewDraft,feedback:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!candidates.length}><AdmIcon name="calendar" size={16} /> تسجيل المقابلة</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>المرشح</th><th>موعد المقابلة</th><th>الدرجة</th><th>النتيجة</th><th>التقييم</th></tr></thead><tbody>{interviews.map(row=><tr key={row.id}><td>{candidateMap.get(row.candidate)?.full_name||"—"}</td><td>{new Date(row.scheduled_at).toLocaleString("ar-EG")}</td><td>{row.score??"—"}</td><td>{{scheduled:"مجدولة",passed:"اجتاز",failed:"لم يجتز",on_hold:"معلق"}[row.result]}</td><td>{row.feedback||"—"}</td></tr>)}</tbody></table>{!interviews.length&&<div className="table-empty">لا توجد مقابلات مسجلة.</div>}</div>
    <form className="form-grid" onSubmit={submitOffer}>
      <label>المرشح المؤهل للعرض<select required value={offerDraft.candidate} onChange={e=>setOfferDraft({...offerDraft,candidate:e.target.value})}><option value="">اختر مرشحًا في مرحلة المقابلة</option>{candidates.filter(c=>c.stage==="interview").map(c=><option key={c.id} value={c.id}>{c.full_name}</option>)}</select></label>
      <label>الراتب المعروض<input required type="number" min="0" step="0.0001" value={offerDraft.salary} onChange={e=>setOfferDraft({...offerDraft,salary:e.target.value})}/></label>
      <label>نوع العقد<select value={offerDraft.contract_type} onChange={e=>setOfferDraft({...offerDraft,contract_type:e.target.value as typeof offerDraft.contract_type})}><option value="permanent">دائم</option><option value="fixed">محدد المدة</option><option value="temporary">مؤقت</option><option value="part_time">دوام جزئي</option></select></label>
      <label>تاريخ بدء العمل المقترح<input required type="date" value={offerDraft.proposed_start_date} onChange={e=>setOfferDraft({...offerDraft,proposed_start_date:e.target.value})}/></label>
      <label>نهاية العقد (إن وجدت)<input type="date" value={offerDraft.contract_end_date} onChange={e=>setOfferDraft({...offerDraft,contract_end_date:e.target.value})}/></label>
      <label>صلاحية العرض حتى<input type="date" value={offerDraft.expires_on} onChange={e=>setOfferDraft({...offerDraft,expires_on:e.target.value})}/></label>
      <label className="form-wide">ملاحظات العرض<input value={offerDraft.notes} onChange={e=>setOfferDraft({...offerDraft,notes:e.target.value})}/></label>
      <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!baseCurrencyId}><AdmIcon name="save" size={16} /> حفظ مسودة العرض الوظيفي</button></div>
    </form>
    <div className="data-table-wrap"><table><thead><tr><th>العرض</th><th>المرشح</th><th>الراتب</th><th>الحالة</th><th>الإجراءات</th></tr></thead><tbody>{offers.map(o=><tr key={o.id}><td>#{o.id}</td><td>{candidateMap.get(o.candidate)?.full_name||"—"}</td><td>{o.salary}</td><td>{offerStatus[o.status]}</td><td><div className="table-actions">{o.status==="draft"&&<button className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentOfferAction(o.id,"send"),"تم إرسال العرض.")}><AdmIcon name="export" size={16} /> إرسال العرض</button>}{o.status==="sent"&&<><button className="primary-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentOfferAction(o.id,"accept"),"تم تسجيل قبول العرض.")}><AdmIcon name="check" size={16} /> قبول</button><button className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentOfferAction(o.id,"decline"),"تم رفض العرض.")}><AdmIcon name="close" size={16} /> رفض</button></>}{o.status==="expired"&&<button className="subtle-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentOfferAction(o.id,"reopen"),"تمت إعادة فتح العرض المنتهي.")}><AdmIcon name="refresh" size={16} /> إعادة فتح</button>}{o.status==="accepted"&&!candidateMap.get(o.candidate)?.employee&&<button className="primary-button" disabled={busy} onClick={()=>void run(()=>hrApi.recruitmentOfferAction(o.id,"hire"),"تم إنشاء ملف الموظف وربط العقد والتاريخ الوظيفي.")}><AdmIcon name="users" size={16} /> تحويل لموظف</button>}{candidateMap.get(o.candidate)?.employee&&<span>ملف موظف #{candidateMap.get(o.candidate)?.employee}</span>}</div></td></tr>)}</tbody></table>{!offers.length&&<div className="table-empty">لا توجد عروض وظيفية بعد.</div>}</div>
    {busy&&<p className="form-hint" aria-live="polite">جارٍ تنفيذ العملية…</p>}
  </section>;
}
