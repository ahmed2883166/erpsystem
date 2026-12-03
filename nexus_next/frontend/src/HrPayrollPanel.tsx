/*
 * الموارد البشرية والمرتبات: ملفات الموظفين والحضور والإجازات والسلف ومكونات الأجر.
 * تدير دورات المرتبات والاحتساب والمراجعة والاعتماد والصرف وسجل تغييرات الراتب.
 */
import AdmIcon from "./AdmIcon";
import DocumentAuditHistoryButton from "./DocumentAuditHistoryButton";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { formatMoney } from "./formatters";
import CustomExcelExportButton from "./CustomExcelExportButton";
import HrEmployeeProfilePanel from "./HrEmployeeProfilePanel";
import HrRecruitmentPanel from "./HrRecruitmentPanel";
import HrEndOfServicePanel from "./HrEndOfServicePanel";
import HrInsuranceBenefitsPanel from "./HrInsuranceBenefitsPanel";
import HrPayrollReportsPanel from "./HrPayrollReportsPanel";
import HrEmployeeAnnualLedgerPanel from "./HrEmployeeAnnualLedgerPanel";
import HrBonusManagementPanel from "./HrBonusManagementPanel";
import { SearchableMultiSelect, SearchableSelect } from "./SearchableSelect";
import { api, hrApi, treasuryApi, type Branch, type Currency, type HrEmployee, type HrPayrollCycle, type HrPayrollResult, type HrPayrollComponent, type HrAttendance, type HrEmployeeComponent, type HrLeaveRequest, type HrEmployeeLoan, type HrPayrollRuleSet, type Account, type TreasuryAccount, type HrEmployeePayReport, type HrSalaryHistory, type HrDisciplinaryAction, type HrBusinessTrip, type HrLeaveBalance, type CompanyMembership, type HrEmployeePayslip, type HrSalaryIncreaseDecision, type HrSalaryIncreasePreview } from "./api";

const statusLabels: Record<string, string> = {
  active: "نشط", leave: "إجازة", unpaid_leave: "إجازة بدون راتب",
  suspended: "موقوف", resigned: "مستقيل", retired: "متقاعد",
};
const payrollStatusLabels: Record<string, string> = { posted: "مرحّل", payment_pending: "بانتظار الصرف", paid: "تم الصرف" };
const employmentStatusLabels: Record<string, string> = {
  permanent: "مثبت", comprehensive_reward: "مكافأة شاملة",
  unpaid_leave: "إجازة بدون عمل", resigned: "استقالة", retired: "معاش",
};
const cycleLabels: Record<string, string> = {
  draft: "مسودة", calculated: "تم الاحتساب", review: "تحت المراجعة",
  approved: "معتمدة", posted: "مرحّلة", payment_pending: "بانتظار اعتماد الصرف", paid: "تم الصرف",
};

// الشاشة الجامعة للموارد البشرية والمرتبات وإدارة تبويبات الموظفين والحضور والدورات.
export default function HrPayrollPanel({ companyId, baseCurrencyId, country }: { companyId: number | null; baseCurrencyId?: number; country?: "EG" | "SA" }) {
  const [tab, setTab] = useState<"employees" | "profile" | "recruitment" | "components" | "attendance" | "assignments" | "discipline" | "businessTrips" | "leaves" | "loans" | "rules" | "payroll" | "endOfService" | "insuranceBenefits" | "payrollReports" | "employeeLedger" | "bonusManagement" | "payslips" | "salaryIncreases">("employees");
  const [membershipRole, setMembershipRole] = useState<CompanyMembership["role"] | null>(null);
  const [employees, setEmployees] = useState<HrEmployee[]>([]);
  const [employeeAccounts, setEmployeeAccounts] = useState<CompanyMembership[]>([]);
  const [cycles, setCycles] = useState<HrPayrollCycle[]>([]);
  const [myPayslips, setMyPayslips] = useState<HrEmployeePayslip[]>([]);
  const [ruleSets, setRuleSets] = useState<HrPayrollRuleSet[]>([]);
  const [components, setComponents] = useState<HrPayrollComponent[]>([]);
  const [attendance, setAttendance] = useState<HrAttendance[]>([]);
  const [employeeComponents, setEmployeeComponents] = useState<HrEmployeeComponent[]>([]);
  const [leaveRequests, setLeaveRequests] = useState<HrLeaveRequest[]>([]);
  const [leaveBalances, setLeaveBalances] = useState<HrLeaveBalance[]>([]);
  const [disciplinaryActions, setDisciplinaryActions] = useState<HrDisciplinaryAction[]>([]);
  const [businessTrips, setBusinessTrips] = useState<HrBusinessTrip[]>([]);
  const [tripTreasuryAccountId, setTripTreasuryAccountId] = useState("");
  const [tripReceivableAccountId, setTripReceivableAccountId] = useState("");
  const [tripExpenseAccountId, setTripExpenseAccountId] = useState("");
  const [tripPayableAccountId, setTripPayableAccountId] = useState("");
  const [loans, setLoans] = useState<HrEmployeeLoan[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [currencies, setCurrencies] = useState<Currency[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [treasuryAccounts, setTreasuryAccounts] = useState<TreasuryAccount[]>([]);
  const [paymentAccountId, setPaymentAccountId] = useState("");
  const [loanDisbursementAccount, setLoanDisbursementAccount] = useState("");
  const [results, setResults] = useState<HrPayrollResult[]>([]);
  const [payReport, setPayReport] = useState<HrEmployeePayReport | null>(null);
  const [salaryHistoryRows, setSalaryHistoryRows] = useState<HrSalaryHistory[]>([]);
  const [salaryIncreaseDecisions, setSalaryIncreaseDecisions] = useState<HrSalaryIncreaseDecision[]>([]);
  const [salaryIncreasePreview, setSalaryIncreasePreview] = useState<HrSalaryIncreasePreview | null>(null);
  const [salaryIncreaseDraft, setSalaryIncreaseDraft] = useState({
    number:"", issued_on:new Date().toISOString().slice(0,10),
    effective_month:new Date(new Date().getFullYear(),new Date().getMonth(),1).toISOString().slice(0,10),
    method:"percentage" as "percentage"|"fixed", value:"0",
    scope:"all" as HrSalaryIncreaseDecision["scope"], department:"",
    employee_ids:[] as number[], excluded_employee_ids:[] as number[],
    reason:"", notes:"",
  });
  const [payReportFrom, setPayReportFrom] = useState(new Date(new Date().getFullYear(),0,1).toISOString().slice(0,10));
  const [payReportTo, setPayReportTo] = useState(new Date().toISOString().slice(0,10));
  const [selectedCycle, setSelectedCycle] = useState<number | null>(null);
  const [selectedPayslip, setSelectedPayslip] = useState<HrPayrollResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [employeeSearch,setEmployeeSearch]=useState("");
  const [loginEmployeeId,setLoginEmployeeId]=useState<number|null>(null);
  const [loginDraft,setLoginDraft]=useState({username:"",email:"",password:""});
  const [employeeDraft, setEmployeeDraft] = useState({code:"",full_name_ar:"",user:"",birth_date:"",national_id:"",insurance_number:"",is_insured:false,insurance_wage:"0",employment_status:"permanent" as HrEmployee["employment_status"],pension_date:"",termination_date:"",branch:"",currency:"",hire_date:new Date().toISOString().slice(0,10),basic_salary:"0"});
  const [componentDraft, setComponentDraft] = useState({code:"",name_ar:"",kind:"earning" as HrPayrollComponent["kind"],method:"fixed" as HrPayrollComponent["method"],default_value:"0",expense_account:"",payable_account:"",affects_taxable_base:false,affects_insurance_base:false,pay_during_unpaid_leave:false,requires_approval:false});
  const [attendanceDraft, setAttendanceDraft] = useState({employee:"",work_date:new Date().toISOString().slice(0,10),status:"present" as HrAttendance["status"],worked_hours:"8",overtime_hours:"0",friday_worked:false,late_minutes:"0"});
  const [attendanceMonth, setAttendanceMonth] = useState(() => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,"0")}`;
  });
  const attendanceDays = useMemo(() => {
    const [year, month] = attendanceMonth.split("-").map(Number);
    if (!year || !month) return [];
    const count = new Date(year, month, 0).getDate();
    return Array.from({length: count}, (_, index) => {
      const day = index + 1;
      return `${year}-${String(month).padStart(2,"0")}-${String(day).padStart(2,"0")}`;
    });
  }, [attendanceMonth]);
  const [assignmentDraft, setAssignmentDraft] = useState({employee:"",component:"",value:"",effective_from:new Date().toISOString().slice(0,10),effective_to:""});
  const [leaveDraft, setLeaveDraft] = useState({employee:"",kind:"annual" as HrLeaveRequest["kind"],start_date:new Date().toISOString().slice(0,10),end_date:new Date().toISOString().slice(0,10),days:"1",reason:""});
  const [businessTripDraft, setBusinessTripDraft] = useState({employee:"",destination:"",purpose:"",start_date:new Date().toISOString().slice(0,10),end_date:new Date().toISOString().slice(0,10),currency:String(baseCurrencyId||""),exchange_rate:"1",exchange_rate_date:new Date().toISOString().slice(0,10),per_diem_rate:"0",per_diem_days:"0",expected_expenses:"0",advance_amount:"0"});

  const [leaveBalanceDraft, setLeaveBalanceDraft] = useState({employee:"",kind:"annual" as HrLeaveBalance["kind"],year:String(new Date().getFullYear()),opening_days:"0",accrued_days:"0",carryover_days:"0",adjustment_days:"0",notes:""});
  const [disciplineDraft, setDisciplineDraft] = useState({employee:"",kind:"written_warning" as HrDisciplinaryAction["kind"],incident_date:new Date().toISOString().slice(0,10),effective_from:"",effective_to:"",deduction_amount:"0",reason:"",employee_response:"",reference:""});
  const [loanDraft, setLoanDraft] = useState({employee:"",reference:"",issue_date:new Date().toISOString().slice(0,10),first_due_date:new Date().toISOString().slice(0,10),receivable_account:"",principal:"0",installment_count:"1",installment_amount:"0",notes:""});
  const [salaryDraft, setSalaryDraft] = useState({employee:"",effective_date:new Date().toISOString().slice(0,10),raise_mode:"percentage" as "percentage"|"amount",raise_value:"0",change_type:"annual_raise",reason:""});
  const [ruleSetDraft, setRuleSetDraft] = useState({name:"",effective_from:new Date().toISOString().slice(0,10),effective_to:"",retirement_age:"60",monthly_daily_divisor:"30",min_base:"",max_base:"",employee_rate:"",employer_rate:"",annual_personal_exemption:"",annual_brackets:'[{"up_to":"","rate":""}]'});
  const taxBracketRows = useMemo(() => {
    try {
      const parsed = JSON.parse(ruleSetDraft.annual_brackets);
      return Array.isArray(parsed) ? parsed.map((item: {up_to?:unknown;rate?:unknown}) => ({
        up_to: String(item.up_to ?? ""), rate: String(item.rate ?? ""),
      })) : [];
    } catch { return []; }
  }, [ruleSetDraft.annual_brackets]);
  const updateTaxBracket = (index:number, field:"up_to"|"rate", value:string) => {
    const rows = taxBracketRows.map((row,i) => i===index ? {...row,[field]:value} : row);
    setRuleSetDraft(old=>({...old,annual_brackets:JSON.stringify(rows)}));
  };
  const addTaxBracket = () => setRuleSetDraft(old=>({...old,annual_brackets:JSON.stringify([...taxBracketRows,{up_to:"",rate:""}])}));
  const removeTaxBracket = (index:number) => setRuleSetDraft(old=>({...old,annual_brackets:JSON.stringify(taxBracketRows.filter((_,i)=>i!==index))}));
  const [cycleDraft, setCycleDraft] = useState({rule_set:"",period_start:new Date(new Date().getFullYear(),new Date().getMonth(),1).toISOString().slice(0,10),period_end:new Date().toISOString().slice(0,10),payment_date:new Date().toISOString().slice(0,10)});

  useEffect(() => {
    if (country === "SA" && componentDraft.method === "progressive_tax") {
      setComponentDraft(old => ({...old, method:"fixed", affects_taxable_base:false}));
    }
  }, [country, componentDraft.method]);

  // تحميل بيانات الموارد البشرية اللازمة للشركة: الموظفون والإعدادات والدورات والتقارير.
const load = async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try {
      const membership = await api.currentMembership(companyId);
      const role = membership.role;
      setMembershipRole(role);
      const canManageHr = ["admin", "accountant", "hr_manager", "hr_officer"].includes(role);
      const canManagePayroll = ["admin", "accountant", "hr_manager", "payroll_officer"].includes(role);
      const canManageAttendance = ["admin", "accountant", "hr_manager", "hr_officer", "attendance_officer"].includes(role);
      const canReadAudit = role === "hr_auditor";
      const canReadEmployee = ["admin", "accountant", "hr_manager", "hr_officer", "payroll_officer", "attendance_officer", "hr_auditor", "employee"].includes(role);
      const canReadFinance = role === "admin" || role === "accountant";
      const canLinkEmployeeAccounts = ["admin", "hr_manager"].includes(role);
      const [employeeRows, cycleRows, branchRows, currencyRows, componentRows, attendanceRows, assignmentRows, leaveRows, leaveBalanceRows, loanRows, ruleRows, accountRows, treasuryRows, disciplineRows, businessTripRows, membershipRows, payslipRows, salaryIncreaseRows] = await Promise.all([
        canReadEmployee ? hrApi.employees(companyId) : Promise.resolve([]),
        canManagePayroll || canReadAudit ? hrApi.payrollCycles(companyId) : Promise.resolve([]),
        canManageHr || canManagePayroll || canManageAttendance || canReadAudit ? api.branches(companyId) : Promise.resolve([]),
        canManagePayroll || canReadAudit ? api.currencies() : Promise.resolve([]),
        canManagePayroll || canReadAudit ? hrApi.payrollComponents(companyId) : Promise.resolve([]),
        canManageAttendance || canReadAudit || role === "employee" ? hrApi.attendance(companyId) : Promise.resolve([]),
        canManagePayroll || canReadAudit ? hrApi.employeeComponents(companyId) : Promise.resolve([]),
        canManageHr || canManageAttendance || canReadAudit || role === "employee" ? hrApi.leaveRequests(companyId) : Promise.resolve([]),
        canManageHr || canReadAudit ? hrApi.leaveBalances(companyId) : Promise.resolve([]),
        canManagePayroll || canReadAudit ? hrApi.employeeLoans(companyId) : Promise.resolve([]),
        canManagePayroll || canReadAudit ? hrApi.payrollRuleSets(companyId) : Promise.resolve([]),
        canReadFinance ? api.accounts(companyId) : Promise.resolve([]),
        canReadFinance ? treasuryApi.accounts(companyId) : Promise.resolve([]),
        canManageHr || canReadAudit ? hrApi.disciplinaryActions(companyId) : Promise.resolve([]),
        canManageHr || canManagePayroll || canReadAudit ? hrApi.businessTrips(companyId) : Promise.resolve([]),
        canLinkEmployeeAccounts ? api.memberships(companyId) : Promise.resolve([]),
        role === "employee" ? hrApi.myPayslips(companyId) : Promise.resolve([]),
        canManagePayroll || canReadAudit ? hrApi.salaryIncreaseDecisions(companyId) : Promise.resolve([]),
      ]);
      setEmployees(employeeRows); setEmployeeAccounts(membershipRows.filter(x=>x.role==="employee"&&x.is_active)); setCycles(cycleRows); setMyPayslips(payslipRows); setSalaryIncreaseDecisions(salaryIncreaseRows); setComponents(componentRows.filter(item=>!item.is_bonus)); setAttendance(attendanceRows); setRuleSets(ruleRows);
      setEmployeeComponents(assignmentRows); setLeaveRequests(leaveRows); setLeaveBalances(leaveBalanceRows); setLoans(loanRows); setDisciplinaryActions(disciplineRows); setBusinessTrips(businessTripRows); setAccounts(accountRows); setTreasuryAccounts(treasuryRows.filter(x=>x.is_active));
      setLoanDisbursementAccount(String(treasuryRows.find(x=>x.is_active)?.id || "")); setTripTreasuryAccountId(old=>old||String(treasuryRows.find(x=>x.is_active)?.id||"")); setTripReceivableAccountId(old=>old||String(accountRows.find(x=>x.is_active&&!x.is_group&&x.allow_posting&&x.nature==="asset")?.id||"")); setTripExpenseAccountId(old=>old||String(accountRows.find(x=>x.is_active&&!x.is_group&&x.allow_posting&&x.nature==="expense")?.id||"")); setTripPayableAccountId(old=>old||String(accountRows.find(x=>x.is_active&&!x.is_group&&x.allow_posting&&x.nature==="liability")?.id||""));
      setBranches(branchRows.filter(x=>x.is_active && x.company===companyId));
      setCurrencies(currencyRows.filter(x=>x.is_active));
      setEmployeeDraft(old=>({...old,branch:old.branch || String(branchRows.find(x=>x.is_active&&x.company===companyId)?.id||""),currency:String(baseCurrencyId||"")}));
      setBusinessTripDraft(old=>({...old,currency:String(baseCurrencyId||"")}));
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل بيانات الموارد البشرية."); }
    finally { setBusy(false); }
  };
  useEffect(()=>{ setEmployees([]);setEmployeeAccounts([]);setMyPayslips([]);setCycles([]);setBusinessTrips([]);setResults([]);setPayReport(null);setSalaryHistoryRows([]);setMembershipRole(null);setError("");setNotice(""); if(companyId) void load(); },[companyId]);
  useEffect(()=>{
    if(!salaryDraft.employee){setSalaryHistoryRows([]);return;}
    let active=true;
    hrApi.salaryHistory(Number(salaryDraft.employee))
      .then(rows=>{if(active)setSalaryHistoryRows(rows);})
      .catch(reason=>{if(active)setError(reason instanceof Error?reason.message:"تعذر تحميل سجل تغييرات الراتب.");});
    return ()=>{active=false;};
  },[salaryDraft.employee,companyId]);

  const submitLeaveBalance = async (event:FormEvent) => {
    event.preventDefault(); if(!companyId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const payload={...leaveBalanceDraft,employee:Number(leaveBalanceDraft.employee),year:Number(leaveBalanceDraft.year)};
      const existing=leaveBalances.find(x=>x.employee===Number(leaveBalanceDraft.employee)&&x.kind===leaveBalanceDraft.kind&&x.year===Number(leaveBalanceDraft.year));
      if(existing) await hrApi.updateLeaveBalance(existing.id,payload); else await hrApi.createLeaveBalance(payload);
      setNotice("تم حفظ رصيد الإجازة. الأيام المستخدمة محسوبة تلقائيًا من الطلبات المعتمدة.");
      setLeaveBalanceDraft(old=>({...old,opening_days:"0",accrued_days:"0",carryover_days:"0",adjustment_days:"0",notes:""}));
      await load();
    } catch(reason) { setError(reason instanceof Error?reason.message:"تعذر حفظ رصيد الإجازة."); }
    finally { setBusy(false); }
  };

  // حفظ بيانات الموظف الجديدة أو تعديلات ملفه.
const submitEmployee = async (event:FormEvent) => {
    event.preventDefault(); if(!companyId) return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createEmployee({...employeeDraft,user:employeeDraft.user?Number(employeeDraft.user):null,birth_date:employeeDraft.birth_date||null,pension_date:employeeDraft.pension_date||null,termination_date:employeeDraft.termination_date||null,company:companyId,branch:Number(employeeDraft.branch),currency:Number(baseCurrencyId||employeeDraft.currency)});
      setEmployeeDraft(old=>({...old,code:"",full_name_ar:"",user:"",birth_date:"",national_id:"",insurance_number:"",is_insured:false,insurance_wage:"0",employment_status:"permanent",pension_date:"",termination_date:"",basic_salary:"0"}));
      setNotice("تم حفظ ملف الموظف."); await load();
    } catch(reason) { setError(reason instanceof Error?reason.message:"تعذر حفظ الموظف."); }
    finally { setBusy(false); }
  };
  const submitEmployeeLogin = async (event:FormEvent) => {
    event.preventDefault();
    if (!loginEmployeeId) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await hrApi.createEmployeeLogin(loginEmployeeId, loginDraft);
      setNotice(result.detail + " اسم المستخدم: " + result.username);
      setLoginEmployeeId(null); setLoginDraft({username:"",email:"",password:""});
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر إنشاء حساب دخول الموظف."); }
    finally { setBusy(false); }
  };

  // تسجيل عنصر استحقاق أو خصم يمكن ربطه بالموظف أو المرتبات.
const submitComponent = async (event:FormEvent) => {
    event.preventDefault();if(!companyId)return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createPayrollComponent({...componentDraft,company:companyId,default_value:componentDraft.default_value,expense_account:componentDraft.expense_account?Number(componentDraft.expense_account):null,payable_account:componentDraft.payable_account?Number(componentDraft.payable_account):null,is_active:true});
      setComponentDraft({code:"",name_ar:"",kind:"earning",method:"fixed",default_value:"0",expense_account:"",payable_account:"",affects_taxable_base:false,affects_insurance_base:false,pay_during_unpaid_leave:false,requires_approval:false});
      setNotice("تم حفظ عنصر المرتب وربط حساباته وإعداداته.");await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر حفظ عنصر المرتب.");}
    finally{setBusy(false);}
  };
  // تحديث حالة حضور موظف في يوم محدد ثم مزامنة بيانات الحضور.
const updateAttendanceCell = async (employeeId:number, workDate:string, nextStatus:HrAttendance["status"]) => {
    const existing = attendance.find(item => item.employee === employeeId && item.work_date === workDate);
    setBusy(true); setError(""); setNotice("");
    try {
      if (existing) {
        await hrApi.updateAttendance(existing.id, {status: nextStatus});
      } else {
        await hrApi.createAttendance({
          employee: employeeId, work_date: workDate, status: nextStatus,
          worked_hours: nextStatus === "present" ? "8" : "0",
          overtime_hours: "0", friday_worked: false, late_minutes: 0,
        });
      }
      setNotice("تم تحديث سجل الحضور.");
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحديث سجل الحضور.");
    } finally { setBusy(false); }
  };

  // حفظ إدخال الحضور المجمع للفترة المحددة.
const submitAttendance = async (event:FormEvent) => {
    event.preventDefault();if(!attendanceDraft.employee)return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createAttendance({...attendanceDraft,employee:Number(attendanceDraft.employee),worked_hours:attendanceDraft.worked_hours,overtime_hours:attendanceDraft.overtime_hours,late_minutes:Number(attendanceDraft.late_minutes)});
      setNotice("تم تسجيل الحضور.");await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر تسجيل الحضور.");}
    finally{setBusy(false);}
  };
  // حفظ ربط مكونات الأجر بالموظف وتواريخ سريانها.
const submitAssignment = async (event:FormEvent) => {
    event.preventDefault();if(!assignmentDraft.employee||!assignmentDraft.component)return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createEmployeeComponent({employee:Number(assignmentDraft.employee),component:Number(assignmentDraft.component),value:assignmentDraft.value===""?null:assignmentDraft.value,effective_from:assignmentDraft.effective_from,effective_to:assignmentDraft.effective_to||null,is_active:true});
      setNotice("تم ربط عنصر المرتب بالموظف بتاريخ السريان المحدد.");await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر ربط عنصر المرتب.");}
    finally{setBusy(false);}
  };
  // تسجيل طلب إجازة الموظف وإرسال بياناته للتحقق والحفظ.
const submitLeave = async (event:FormEvent) => {
    event.preventDefault();if(!leaveDraft.employee)return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createLeaveRequest({...leaveDraft,employee:Number(leaveDraft.employee)});
      setNotice("تم تسجيل طلب الإجازة في انتظار الاعتماد.");await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر تسجيل الإجازة.");}
    finally{setBusy(false);}
  };
  // تسجيل سلفة الموظف وجدول أو بيانات استردادها.
const submitLoan = async (event:FormEvent) => {
    event.preventDefault();if(!loanDraft.employee)return;
    const count=Number(loanDraft.installment_count), principal=Number(loanDraft.principal), regular=Number(loanDraft.installment_amount);
    if(count<1||regular<=0||regular*(count-1)>=principal){setError("قيمة الأقساط غير متوافقة مع أصل السلفة.");return;}
    setBusy(true);setError("");setNotice("");
    try {
      const first=new Date(loanDraft.first_due_date+"T12:00:00");
      const installments=Array.from({length:count},(_,i)=>{
        const due=new Date(first);const day=first.getDate();due.setDate(1);due.setMonth(first.getMonth()+i);
        const lastDay=new Date(due.getFullYear(),due.getMonth()+1,0).getDate();due.setDate(Math.min(day,lastDay));
        const amount=i===count-1?principal-regular*(count-1):regular;
        return {due_date:due.toISOString().slice(0,10),amount:amount.toFixed(4)};
      });
      await hrApi.createEmployeeLoanWithSchedule({...loanDraft,employee:Number(loanDraft.employee),receivable_account:Number(loanDraft.receivable_account),principal:principal.toFixed(4),installment_count:count,installment_amount:regular.toFixed(4),installments});
      setNotice("تم تسجيل السلفة وإنشاء جدول أقساطها دفعة واحدة.");await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر تسجيل السلفة أو جدول أقساطها.");}
    finally{setBusy(false);}
  };
  const disburseLoan = async (loanId:number) => {
    const loan=loans.find(row=>row.id===loanId);
    if(!loan)return;
    if(!loan.disbursement_transaction && !loanDisbursementAccount){setError("اختر الخزينة أو البنك الذي سيتم صرف السلفة منه.");return;}
    setBusy(true);setError("");setNotice("");
    try {
      const result=await hrApi.disburseEmployeeLoan(loanId,Number(loanDisbursementAccount || 0));
      setNotice(result.approval_pending ? (result.detail || "تم تجهيز مستند الصرف وينتظر الاعتماد المالي.") : "تم صرف السلفة وترحيل قيدها المحاسبي.");
      await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر صرف السلفة.");}
    finally{setBusy(false);}
  };
  const selectedSalaryEmployee=employees.find(employee=>employee.id===Number(salaryDraft.employee));
  const salaryBeforeEffectiveDate=(()=>{
    if(!selectedSalaryEmployee)return 0;
    const prior=salaryHistoryRows
      .filter(row=>row.effective_date<salaryDraft.effective_date)
      .sort((a,b)=>a.effective_date.localeCompare(b.effective_date)||a.id-b.id);
    if(prior.length)return Number(prior[prior.length-1].new_salary);
    const first=[...salaryHistoryRows].sort((a,b)=>a.effective_date.localeCompare(b.effective_date)||a.id-b.id)[0];
    return first?Number(first.previous_salary):Number(selectedSalaryEmployee.basic_salary);
  })();
  const salaryIncrease=Number(salaryDraft.raise_value||0);
  const calculatedNewSalary=salaryDraft.raise_mode==="percentage"
    ? salaryBeforeEffectiveDate*(1+salaryIncrease/100)
    : salaryBeforeEffectiveDate+salaryIncrease;
  // تسجيل تغيير الراتب مع تاريخ السريان وحفظ سجل تاريخ الأجر.
const submitSalaryChange = async (event:FormEvent) => {
    event.preventDefault();if(!salaryDraft.employee)return;
    if(!Number.isFinite(calculatedNewSalary)||calculatedNewSalary<0||salaryIncrease<0){
      setError("قيمة الزيادة أو الراتب الناتج غير صحيحة.");return;
    }
    if(salaryHistoryRows.some(row=>row.effective_date===salaryDraft.effective_date)){
      setError("يوجد تغيير راتب مسجل بالفعل في تاريخ السريان نفسه لهذا الموظف.");return;
    }
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createSalaryChange({
        employee:Number(salaryDraft.employee),effective_date:salaryDraft.effective_date,
        new_salary:calculatedNewSalary.toFixed(4),change_type:salaryDraft.change_type,reason:salaryDraft.reason,
      });
      setNotice("تم تسجيل الزيادة مع تاريخ السريان، وحُفظ الراتب السابق والجديد في سجل غير قابل للتعديل."); 
      setSalaryDraft(old=>({...old,raise_value:"0",reason:""}));
      setSalaryHistoryRows(await hrApi.salaryHistory(Number(salaryDraft.employee)));
      await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر تسجيل تغيير الراتب.");}
    finally{setBusy(false);}
  };
  // حفظ مجموعة قواعد المرتبات والتأمينات والإعدادات السنوية.
const submitRuleSet = async (event:FormEvent) => {
    event.preventDefault();if(!companyId||!country)return;
    setBusy(true);setError("");setNotice("");
    try {
      const configuration={
        monthly_daily_divisor:Number(ruleSetDraft.monthly_daily_divisor),
        insurance:{min_base:Number(ruleSetDraft.min_base),max_base:Number(ruleSetDraft.max_base),employee_rate:Number(ruleSetDraft.employee_rate),employer_rate:Number(ruleSetDraft.employer_rate)},
        ...(country === "EG" ? (() => {
          const brackets=JSON.parse(ruleSetDraft.annual_brackets);
          if(!Array.isArray(brackets)) throw new Error("شرائح ضريبة المرتبات يجب أن تكون مصفوفة JSON.");
          return {tax:{annual_personal_exemption:Number(ruleSetDraft.annual_personal_exemption),annual_brackets:brackets}};
        })() : {}),
      };
      await hrApi.createPayrollRuleSet({company:companyId,country,name:ruleSetDraft.name,effective_from:ruleSetDraft.effective_from,effective_to:ruleSetDraft.effective_to||null,retirement_age:Number(ruleSetDraft.retirement_age),configuration,is_active:true});
      setNotice("تم حفظ مجموعة القواعد بتاريخ سريان محدد. راجع القيم القانونية قبل استخدامها.");await load();
    } catch(reason){setError(reason instanceof Error?reason.message:"تعذر حفظ مجموعة القواعد.");}
    finally{setBusy(false);}
  };
  // إنشاء أو حفظ دورة المرتبات للفترة المختارة.
const submitCycle = async (event:FormEvent) => {
    event.preventDefault();if(!companyId)return;
    setBusy(true);setError("");setNotice("");
    try {
      await hrApi.createPayrollCycle({...cycleDraft,company:companyId,rule_set:cycleDraft.rule_set?Number(cycleDraft.rule_set):null});
      setNotice("تم إنشاء دورة المرتبات كمسودة دون ترحيل محاسبي.");await load();
    } catch(reason) { setError(reason instanceof Error?reason.message:"تعذر إنشاء دورة المرتبات."); }
    finally { setBusy(false); }
  };
  // غلاف موحد لتنفيذ إجراءات الدورة وإظهار رسالة النجاح أو الخطأ وتحديث البيانات.
const action = async (fn:()=>Promise<unknown>, success:string) => {
    setBusy(true);setError("");setNotice("");
    try { await fn();setNotice(success);await load(); }
    catch(reason){setError(reason instanceof Error?reason.message:"تعذر تنفيذ الإجراء.");}
    finally{setBusy(false);}
  };
  // تحميل تفاصيل نتائج احتساب دورة مرتبات بعينها.
const showResults = async (cycleId:number) => {
    setBusy(true);setError("");setSelectedCycle(cycleId);
    try {setResults(await hrApi.payrollResults(cycleId));}
    catch(reason){setError(reason instanceof Error?reason.message:"تعذر تحميل نتائج المرتبات.");}
    finally{setBusy(false);}
  };

  // تحميل تقرير إجمالي مستحقات الموظف وفق نطاق التاريخ والفلاتر.
const loadEmployeePayReport = async () => {
    if (!companyId) return;
    setBusy(true); setError(""); setPayReport(null);
    try {
      setPayReport(await hrApi.employeePayReport(companyId, payReportFrom, payReportTo));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحميل تقرير إجمالي مرتبات الموظفين.");
    } finally { setBusy(false); }
  };
  const reportColumns = useMemo(() => {
    const columns = new Map<string,{code:string;name:string;kind:string}>();
    for (const employee of payReport?.employees ?? []) {
      for (const component of employee.components) {
        const key = `${component.code}|${component.kind}`;
        if (!columns.has(key)) columns.set(key,{code:component.code,name:component.name,kind:component.kind});
      }
    }
    return [...columns.values()];
  },[payReport]);
  // تصدير تقرير مستحقات الموظفين إلى ملف قابل للتنزيل.
const exportEmployeePayReport = () => {
    if (!payReport) return;
    const rows = [
      ["كود الموظف","الموظف","الفرع","القسم","العملة","عدد الدورات",...reportColumns.map(column=>column.name),"الاستحقاقات","استقطاعات الموظف","حصة صاحب العمل","صافي المرتب","تكلفة الشركة"],
      ...payReport.employees.map(employee=>[
        employee.employee_code,employee.employee_name,employee.branch,employee.department,employee.currency,employee.cycle_count,
        ...reportColumns.map(column=>employee.components.filter(item=>item.code===column.code&&item.kind===column.kind).reduce((sum,item)=>sum+Number(item.amount),0)),
        employee.earnings,employee.employee_deductions,employee.employer_share,employee.net_pay,employee.company_cost
      ])
    ];
    if (payReport.totals) rows.push(["","الإجمالي","","","",...Array(reportColumns.length).fill(""),payReport.totals.earnings,payReport.totals.employee_deductions,payReport.totals.employer_share,payReport.totals.net_pay,payReport.totals.company_cost]);
    const csvCell = (value: unknown) => { const text = String(value ?? ""); const safe = typeof value === "string" && /^\s*[=+\-@]/.test(text) ? "'" + text : text; return '"' + safe.replace(/"/g, '""') + '"' ; };
    const csv = rows.map(row => row.map(csvCell).join(",")).join("\r\n");
    const blob = new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `employee-payroll-${payReport.date_from}-${payReport.date_to}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const totals = useMemo(()=>results.reduce((a,r)=>({
    net:a.net+Number(r.net_pay), cost:a.cost+Number(r.company_cost),
    employer:a.employer+Number(r.employer_share_total),
  }),{net:0,cost:0,employer:0}),[results]);
  const dynamicPayrollColumns=Array.from(new Map(results.flatMap(r=>r.lines.filter(line=>line.code!=="EMPLOYER_SHARE_DISPLAY"&&line.code!=="EMPLOYER_SHARE_OFFSET").map(line=>[line.code,{code:line.code,name:line.name,kind:line.kind}]))).values());
  const money=(v:string|number)=>formatMoney(v);
  const canEditEmployeeMaster = ["admin", "accountant", "hr_manager", "hr_officer"].includes(membershipRole || "");
  const canViewCompensation = ["admin", "accountant", "hr_manager", "payroll_officer", "hr_auditor", "employee"].includes(membershipRole || "");
  const allowedTabs = useMemo(() => {
    const all = ["employees", "profile", "recruitment", "components", "attendance", "assignments", "discipline", "businessTrips", "leaves", "loans", "rules", "payroll", "salaryIncreases", "endOfService", "insuranceBenefits", "payrollReports", "employeeLedger", "bonusManagement"];
    const roleTabs: Record<string, string[]> = {
      admin: all, accountant: all, hr_manager: all,
      hr_officer: ["employees", "profile", "recruitment", "leaves", "discipline"],
      payroll_officer: ["employees", "components", "assignments", "loans", "rules", "payroll", "salaryIncreases", "insuranceBenefits", "payrollReports", "employeeLedger", "bonusManagement"],
      attendance_officer: ["employees", "attendance", "leaves"],
      hr_auditor: all, employee: ["employees", "profile", "leaves", "payslips"],
      viewer: [], warehouse_clerk: [],
    };
    return membershipRole ? roleTabs[membershipRole] || [] : [];
  }, [membershipRole]);
  useEffect(() => {
    if (allowedTabs.length && !allowedTabs.includes(tab)) setTab(allowedTabs[0] as typeof tab);
  }, [allowedTabs, tab]);

  if(!companyId) return <section className="work-panel"><div className="empty-state">اختر الشركة لفتح الموارد البشرية والمرتبات.</div></section>;
  return <section className="work-panel hr-payroll-panel">
    <div className="work-panel-head"><div><h2>الموارد البشرية والمرتبات</h2><p>إدارة الموظفين وعناصر الأجر ودورات المرتبات — تشغيل هجين بإدخال يدوي واحتساب تلقائي</p></div><div className="table-actions">{tab === "employees" && !["hr_manager", "hr_officer", "payroll_officer", "attendance_officer", "hr_auditor", "employee"].includes(membershipRole || "") && <CustomExcelExportButton resource="employees" companyId={companyId} />}<span className="coming-soon">مرحلة التأسيس</span></div></div>
    <div className="hr-tabs" role="tablist" style={{display:"flex",gap:8,margin:"18px 0"}}>
      {allowedTabs.includes("employees") && (<button type="button" className={tab==="employees"?"primary-button":"subtle-button"} onClick={()=>setTab("employees")}><AdmIcon name="users" size={16} /> ملفات الموظفين</button>)}
      {allowedTabs.includes("profile") && (<button type="button" className={tab==="profile"?"primary-button":"subtle-button"} onClick={()=>setTab("profile")}><AdmIcon name="hr" size={16} /> الملف الوظيفي</button>)}
      {allowedTabs.includes("recruitment") && (<button type="button" className={tab==="recruitment"?"primary-button":"subtle-button"} onClick={()=>setTab("recruitment")}><AdmIcon name="users" size={16} /> الهيكل والتوظيف</button>)}
      {allowedTabs.includes("components") && (<button type="button" className={tab==="components"?"primary-button":"subtle-button"} onClick={()=>setTab("components")}><AdmIcon name="settings" size={16} /> عناصر المرتب</button>)}
      {allowedTabs.includes("attendance") && (<button type="button" className={tab==="attendance"?"primary-button":"subtle-button"} onClick={()=>setTab("attendance")}><AdmIcon name="calendar" size={16} /> الحضور</button>)}
      {allowedTabs.includes("assignments") && (<button type="button" className={tab==="assignments"?"primary-button":"subtle-button"} onClick={()=>setTab("assignments")}><AdmIcon name="users" size={16} /> عناصر الموظفين</button>)}
      {allowedTabs.includes("leaves") && (<button type="button" className={tab==="leaves"?"primary-button":"subtle-button"} onClick={()=>setTab("leaves")}><AdmIcon name="calendar" size={16} /> الإجازات</button>)}
      {allowedTabs.includes("payslips") && (<button type="button" className={tab==="payslips"?"primary-button":"subtle-button"} onClick={()=>setTab("payslips")}><AdmIcon name="reports" size={16} /> مفردات الراتب</button>)}
      {allowedTabs.includes("discipline") && (<button type="button" className={tab==="discipline"?"primary-button":"subtle-button"} onClick={()=>setTab("discipline")}><AdmIcon name="reports" size={16} /> الجزاءات والتحقيقات</button>)}
      {allowedTabs.includes("businessTrips") && (<button type="button" className={tab==="businessTrips"?"primary-button":"subtle-button"} onClick={()=>setTab("businessTrips")}><AdmIcon name="reports" size={16} /> مأموريات العمل</button>)}
      {allowedTabs.includes("loans") && (<button type="button" className={tab==="loans"?"primary-button":"subtle-button"} onClick={()=>setTab("loans")}><AdmIcon name="treasury" size={16} /> السلف</button>)}
      {allowedTabs.includes("rules") && (<button type="button" className={tab==="rules"?"primary-button":"subtle-button"} onClick={()=>setTab("rules")}><AdmIcon name="settings" size={16} /> القواعد القانونية</button>)}
      {allowedTabs.includes("payroll") && (<button type="button" className={tab==="payroll"?"primary-button":"subtle-button"} onClick={()=>setTab("payroll")}><AdmIcon name="calendar" size={16} /> دورات المرتبات</button>)}
      {allowedTabs.includes("salaryIncreases") && (<button type="button" className={tab==="salaryIncreases"?"primary-button":"subtle-button"} onClick={()=>{setSalaryIncreasePreview(null);setTab("salaryIncreases");}}><AdmIcon name="reports" size={16} /> قرارات الزيادة</button>)}
      {allowedTabs.includes("endOfService") && (<button type="button" className={tab==="endOfService"?"primary-button":"subtle-button"} onClick={()=>setTab("endOfService")}><AdmIcon name="hr" size={16} /> نهاية الخدمة</button>)}
      {allowedTabs.includes("insuranceBenefits") && (<button type="button" className={tab==="insuranceBenefits"?"primary-button":"subtle-button"} onClick={()=>setTab("insuranceBenefits")}><AdmIcon name="tax" size={16} /> التأمينات والمزايا</button>)}
      {allowedTabs.includes("payrollReports") && (<button type="button" className={tab==="payrollReports"?"primary-button":"subtle-button"} onClick={()=>setTab("payrollReports")}><AdmIcon name="reports" size={16} /> تقارير الرواتب والضرائب</button>)}
      {allowedTabs.includes("employeeLedger") && (<button type="button" className={tab==="employeeLedger"?"primary-button":"subtle-button"} onClick={()=>setTab("employeeLedger")}><AdmIcon name="reports" size={16} /> السجل المالي السنوي</button>)}
      {allowedTabs.includes("bonusManagement") && (<button type="button" className={tab==="bonusManagement"?"primary-button":"subtle-button"} onClick={()=>setTab("bonusManagement")}><AdmIcon name="reports" size={16} /> المكافآت</button>)}
      <button type="button" className="subtle-button" onClick={()=>void load()} disabled={busy}><AdmIcon name="refresh" size={16} /> تحديث البيانات</button>
    </div>
    {error&&<div className="error-banner">{error}</div>}{notice&&<div className="success-banner">{notice}</div>}
    {tab==="employees"&&<>
      {canEditEmployeeMaster && (
      <form className="journal-form" onSubmit={submitEmployee}>
        <label>كود الموظف<input required maxLength={30} value={employeeDraft.code} onChange={e=>setEmployeeDraft({...employeeDraft,code:e.target.value})}/></label>
        <label>اسم الموظف<input required value={employeeDraft.full_name_ar} onChange={e=>setEmployeeDraft({...employeeDraft,full_name_ar:e.target.value})}/></label>
        {["admin", "hr_manager"].includes(membershipRole || "") && <label>حساب الدخول المرتبط<SearchableSelect ariaLabel="حساب الدخول المرتبط" placeholder="بدون حساب موظف" value={employeeDraft.user} onChange={value=>setEmployeeDraft({...employeeDraft,user:value})} options={employeeAccounts.map(account=>({value:String(account.user),label:account.display_name||account.username,description:"@"+account.username}))}/></label>}
        <label>{country==="EG"?"الرقم القومي (14 رقمًا)":"رقم الهوية"}<input inputMode="numeric" maxLength={country==="EG"?14:32} pattern={country==="EG"?"[0-9]{14}":undefined} value={employeeDraft.national_id} onChange={e=>setEmployeeDraft({...employeeDraft,national_id:e.target.value.replace(/\D/g,"")})}/></label>
        <label>الرقم التأميني<input inputMode="numeric" value={employeeDraft.insurance_number} onChange={e=>setEmployeeDraft({...employeeDraft,insurance_number:e.target.value})}/></label>
        {canViewCompensation && <label>الموقف من التأمينات<select value={employeeDraft.is_insured ? "insured" : "not_insured"} onChange={e=>setEmployeeDraft({...employeeDraft,is_insured:e.target.value==="insured",insurance_wage:employeeDraft.insurance_wage})}><option value="insured">خاضع للتأمينات</option><option value="not_insured">غير خاضع للتأمينات</option></select></label>}
        {canViewCompensation && employeeDraft.is_insured && <label>الأجر التأميني<input required type="number" min="0.01" step="0.01" value={employeeDraft.insurance_wage} onChange={e=>setEmployeeDraft({...employeeDraft,insurance_wage:e.target.value})}/></label>}
        <label>الموقف من العمل<select value={employeeDraft.employment_status} onChange={e=>setEmployeeDraft({...employeeDraft,employment_status:e.target.value as HrEmployee["employment_status"],pension_date:e.target.value==="retired"?employeeDraft.pension_date:"",termination_date:e.target.value==="resigned"?employeeDraft.termination_date:""})}><option value="permanent">مثبت</option><option value="comprehensive_reward">مكافأة شاملة</option><option value="unpaid_leave">إجازة بدون عمل</option><option value="resigned">استقالة</option><option value="retired">معاش</option></select></label>
        {employeeDraft.employment_status==="retired" && <label>تاريخ الإحالة للمعاش<input required type="date" value={employeeDraft.pension_date} onChange={e=>setEmployeeDraft({...employeeDraft,pension_date:e.target.value})}/></label>}
        {employeeDraft.employment_status==="resigned" && <label>تاريخ انتهاء الخدمة<input required type="date" value={employeeDraft.termination_date} onChange={e=>setEmployeeDraft({...employeeDraft,termination_date:e.target.value})}/></label>}
        <label>الفرع<SearchableSelect required ariaLabel="الفرع" placeholder="اختر الفرع" value={employeeDraft.branch} onChange={value=>setEmployeeDraft({...employeeDraft,branch:value})} options={branches.map(branch=>({value:String(branch.id),label:branch.name_ar,description:branch.code}))}/></label>
        <label>عملة الراتب (عملة الشركة الأساسية)<select required disabled value={String(baseCurrencyId||employeeDraft.currency)}>{currencies.filter(x=>x.id===Number(baseCurrencyId||employeeDraft.currency)).map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
        <label>تاريخ الميلاد<input type="date" max={employeeDraft.hire_date} value={employeeDraft.birth_date} onChange={e=>setEmployeeDraft({...employeeDraft,birth_date:e.target.value})}/></label>
        <label>تاريخ التعيين<input required type="date" value={employeeDraft.hire_date} onChange={e=>setEmployeeDraft({...employeeDraft,hire_date:e.target.value})}/></label>
        {canViewCompensation && <label>الراتب الأساسي<input required type="number" min="0" step="0.01" value={employeeDraft.basic_salary} onChange={e=>setEmployeeDraft({...employeeDraft,basic_salary:e.target.value})}/></label>}
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!branches.length||!currencies.length}>{busy?"جارٍ الحفظ…":"حفظ ملف الموظف"}</button></div>
      </form>
      )}
      <div className="section-heading" style={{marginTop:24}}><div><h2>سجل الموظفين</h2><p>البيانات الأساسية والحالة الوظيفية</p></div><span className="module-count">{employees.length} موظف</span></div>
      <div className="table-toolbar"><input aria-label="البحث في سجل الموظفين" placeholder="ابحث بكود الموظف أو الاسم أو الفرع…" value={employeeSearch} onChange={e=>setEmployeeSearch(e.target.value)}/><span className="module-count">{employees.filter(e=>`${e.code} ${e.full_name_ar} ${e.branch_name}`.toLocaleLowerCase("ar").includes(employeeSearch.trim().toLocaleLowerCase("ar"))).length} من {employees.length} موظف</span></div>
      <div className="data-table-wrap hr-employee-table-scroll"><table><thead><tr><th>الكود</th><th>اسم الموظف</th><th>الفرع</th><th>تاريخ التعيين</th>{canViewCompensation && <><th>الأساسي</th><th>الأجر التأميني</th></>}<th>الموقف من العمل</th><th>الحالة التشغيلية</th>{["admin","hr_manager"].includes(membershipRole||"") && <th>حساب الدخول</th>}</tr></thead><tbody>
        {employees.filter(e=>`${e.code} ${e.full_name_ar} ${e.branch_name}`.toLocaleLowerCase("ar").includes(employeeSearch.trim().toLocaleLowerCase("ar"))).map(e=><tr key={e.id}><td className="code-cell">{e.code}</td><td>{e.full_name_ar}</td><td>{e.branch_name}</td><td>{e.hire_date}</td>{canViewCompensation && <><td>{money(e.basic_salary)} {e.currency_code}</td><td>{e.is_insured ? `${money(e.insurance_wage)} ${e.currency_code}` : "غير خاضع"}</td></>}<td>{employmentStatusLabels[e.employment_status]||e.employment_status}</td><td><span className="status-pill">{statusLabels[e.status]||e.status}</span></td>{["admin","hr_manager"].includes(membershipRole||"") && <td>{e.user ? <span className="status-pill">مرتبط</span> : <button type="button" className="subtle-button" onClick={()=>{setLoginEmployeeId(e.id);setLoginDraft({username:e.code,email:e.email||"",password:""});}}>إنشاء بيانات الدخول</button>}</td>}</tr>)}
      </tbody></table>{!employees.length&&<div className="table-empty">{busy?"جارٍ التحميل…":"لا يوجد موظفون مسجلون."}</div>}{employees.length>0&&!employees.some(e=>`${e.code} ${e.full_name_ar} ${e.branch_name}`.toLocaleLowerCase("ar").includes(employeeSearch.trim().toLocaleLowerCase("ar")))&&<div className="table-empty">لا يوجد موظفون مطابقون للبحث.</div>}</div>
      {loginEmployeeId !== null && <form className="journal-form" onSubmit={submitEmployeeLogin} style={{marginTop:16}}><div className="section-heading form-wide"><div><h3>إنشاء حساب دخول للموظف</h3><p>سيُنشأ مستخدم بدور «موظف» ويرتبط بملفه الحالي، مع صلاحية على فرعه فقط.</p></div><button type="button" className="subtle-button" onClick={()=>setLoginEmployeeId(null)}>إلغاء</button></div><label>اسم المستخدم<input required maxLength={150} value={loginDraft.username} onChange={e=>setLoginDraft({...loginDraft,username:e.target.value})}/></label><label>البريد الإلكتروني<input type="email" value={loginDraft.email} onChange={e=>setLoginDraft({...loginDraft,email:e.target.value})}/></label><label>كلمة المرور الأولية<input required type="password" minLength={10} autoComplete="new-password" value={loginDraft.password} onChange={e=>setLoginDraft({...loginDraft,password:e.target.value})}/></label><div className="form-actions form-wide"><button className="primary-button" disabled={busy}>إنشاء وربط حساب الموظف</button></div></form>}
    </>}
    {tab==="components"&&<>
      <form className="journal-form" onSubmit={submitComponent}>
        <label>كود العنصر<input required maxLength={32} value={componentDraft.code} onChange={e=>setComponentDraft({...componentDraft,code:e.target.value})}/></label>
        <label>اسم العنصر<input required value={componentDraft.name_ar} onChange={e=>setComponentDraft({...componentDraft,name_ar:e.target.value})}/></label>
        <label>نوع العنصر<select value={componentDraft.kind} onChange={e=>setComponentDraft({...componentDraft,kind:e.target.value as HrPayrollComponent["kind"]})}><option value="earning">استحقاق</option><option value="deduction">استقطاع موظف</option><option value="employer_share">حصة صاحب العمل</option></select></label>
        <label>طريقة الحساب<select value={componentDraft.method} onChange={e=>setComponentDraft({...componentDraft,method:e.target.value as HrPayrollComponent["method"]})}><option value="fixed">مبلغ ثابت (حافز أو بدل)</option><option value="percent_basic">نسبة من الأساسي (حافز)</option><option value="per_day">حسب الأيام</option><option value="per_hour">الإضافي حسب الساعات</option><option value="friday_double_day">مقابل عمل الجمعة (ضعف اليومية)</option><option value="employee_insurance">تأمينات الموظف حسب القواعد</option><option value="employer_insurance">تأمينات صاحب العمل حسب القواعد</option>{country === "EG" && <option value="progressive_tax">ضريبة شرائح حسب القواعد المصرية</option>}<option value="manual">إدخال يدوي</option></select></label>
        <label>القيمة الافتراضية<input type="number" min="0" step="0.0001" value={componentDraft.default_value} onChange={e=>setComponentDraft({...componentDraft,default_value:e.target.value})}/></label>
        <label>حساب المصروف (للاستحقاق/حصة صاحب العمل)<select value={componentDraft.expense_account} onChange={e=>setComponentDraft({...componentDraft,expense_account:e.target.value})}><option value="">الحساب الافتراضي لمصروف المرتبات</option>{accounts.filter(a=>a.nature==="expense"&&a.is_active&&!a.is_group&&a.allow_posting).map(a=><option key={a.id} value={a.id}>{a.code} — {a.name_ar}</option>)}</select></label>
        <label>حساب الالتزام (للاستقطاع/حصة صاحب العمل)<select value={componentDraft.payable_account} onChange={e=>setComponentDraft({...componentDraft,payable_account:e.target.value})}><option value="">اختر حساب الالتزام</option>{accounts.filter(a=>a.nature==="liability"&&a.is_active&&!a.is_group&&a.allow_posting).map(a=><option key={a.id} value={a.id}>{a.code} — {a.name_ar}</option>)}</select></label>
        {country === "EG" && <label className="checkbox-filter"><input type="checkbox" checked={componentDraft.affects_taxable_base} onChange={e=>setComponentDraft({...componentDraft,affects_taxable_base:e.target.checked})}/> يدخل في وعاء ضريبة المرتبات</label>}
        <label className="checkbox-filter"><input type="checkbox" checked={componentDraft.affects_insurance_base} onChange={e=>setComponentDraft({...componentDraft,affects_insurance_base:e.target.checked})}/> يدخل في وعاء التأمينات</label>
        {componentDraft.kind === "earning" && <label className="checkbox-filter"><input type="checkbox" checked={componentDraft.pay_during_unpaid_leave} onChange={e=>setComponentDraft({...componentDraft,pay_during_unpaid_leave:e.target.checked})}/> يستمر صرف هذا البدل أثناء الإجازة بدون راتب</label>}
        <label className="checkbox-filter"><input type="checkbox" checked={componentDraft.requires_approval} onChange={e=>setComponentDraft({...componentDraft,requires_approval:e.target.checked})}/> يتطلب اعتمادًا قبل الصرف</label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy}><AdmIcon name="save" size={16} /> حفظ عنصر المرتب</button></div>
      </form>
      <div className="section-heading" style={{marginTop:24}}><div><h2>عناصر المرتب المعرفة</h2><p>استحقاقات واستقطاعات الموظف وحصة صاحب العمل</p></div><span className="module-count">{components.length} عنصر</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>الكود</th><th>اسم العنصر</th><th>النوع</th><th>طريقة الحساب</th><th>القيمة الافتراضية</th><th>أثناء الإجازة بدون راتب</th></tr></thead><tbody>{components.map(x=><tr key={x.id}><td>{x.code}</td><td>{x.name_ar}</td><td>{x.kind==="earning"?"استحقاق":x.kind==="deduction"?"استقطاع موظف":"حصة صاحب العمل"}</td><td>{x.method}</td><td>{money(x.default_value)}</td><td>{x.kind==="earning"?(x.pay_during_unpaid_leave?"يستمر":"لا يستمر"):"—"}</td></tr>)}</tbody></table>{!components.length&&<div className="table-empty">لا توجد عناصر مرتبات معرفة.</div>}</div>
    </>}
    {tab==="attendance"&&<>
      <div className="asset-report-filters">
        <label>الشهر والسنة<input type="month" value={attendanceMonth} onChange={e=>setAttendanceMonth(e.target.value)}/></label>
        <span className="module-count">{attendance.filter(x=>x.work_date.startsWith(attendanceMonth)).length} سجل في الشهر</span>
      </div>
      <div className="asset-report-note">جدول الحضور الشهري: الموظفون في الصفوف والأيام في الأعمدة. تغيير الحالة يحفظها مباشرة؛ الأيام الفارغة لا تُسجل تلقائيًا.</div>
      <div className="data-table-wrap" style={{overflowX:"auto"}}>
        <table style={{minWidth:`${attendanceDays.length*86+220}px`}}>
          <thead><tr><th style={{position:"sticky",right:0,background:"var(--surface, #fff)",zIndex:2,minWidth:190}}>الموظف</th>{attendanceDays.map(day=><th key={day} style={{minWidth:82,textAlign:"center"}}>{Number(day.slice(-2))}</th>)}</tr></thead>
          <tbody>{employees.map(employee=><tr key={employee.id}>
            <th style={{position:"sticky",right:0,background:"var(--surface, #fff)",zIndex:1,textAlign:"right"}}>{employee.code} — {employee.full_name_ar}</th>
            {attendanceDays.map(day=>{
              const record=attendance.find(item=>item.employee===employee.id&&item.work_date===day);
              return <td key={day} style={{padding:"4px"}}>
                <select title={record?.entered_by_name ? "سجلها: "+record.entered_by_name : record ? "مسؤول التسجيل غير مسجل في السجل القديم" : "لم يُسجل الحضور"} aria-label={`حالة ${employee.full_name_ar} بتاريخ ${day}`} value={record?.status||""}
                  disabled={busy} onChange={e=>{const value=e.target.value as HrAttendance["status"];if(value)void updateAttendanceCell(employee.id,day,value);}}
                  style={{width:"100%",minWidth:76,fontSize:12,padding:"5px 2px"}}>
                  <option value="">—</option><option value="present">حضور</option><option value="absent">غياب</option>
                  <option value="leave">إجازة</option><option value="unpaid_leave">بدون راتب</option><option value="holiday">عطلة</option>
                </select>
              </td>;
            })}
          </tr>)}
          {!employees.length&&<tr><td colSpan={attendanceDays.length+1}>لا يوجد موظفون لعرضهم.</td></tr>}
        </tbody>
        </table>
      </div>
      <form className="journal-form" onSubmit={submitAttendance} style={{marginTop:20}}>
        <div className="section-heading form-wide"><div><h3>تفاصيل يوم عمل</h3><p>لإضافة ساعات العمل والإضافي والتأخير وعمل الجمعة</p></div></div>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={attendanceDraft.employee} onChange={value=>setAttendanceDraft({...attendanceDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>التاريخ<input required type="date" value={attendanceDraft.work_date} onChange={e=>setAttendanceDraft({...attendanceDraft,work_date:e.target.value})}/></label>
        <label>الحالة<select value={attendanceDraft.status} onChange={e=>setAttendanceDraft({...attendanceDraft,status:e.target.value as HrAttendance["status"]})}><option value="present">حضور</option><option value="absent">غياب</option><option value="leave">إجازة</option><option value="unpaid_leave">إجازة بدون راتب</option><option value="holiday">عطلة</option></select></label>
        <label>ساعات العمل<input type="number" min="0" step="0.25" value={attendanceDraft.worked_hours} onChange={e=>setAttendanceDraft({...attendanceDraft,worked_hours:e.target.value})}/></label>
        <label>ساعات إضافية<input type="number" min="0" step="0.25" value={attendanceDraft.overtime_hours} onChange={e=>setAttendanceDraft({...attendanceDraft,overtime_hours:e.target.value})}/></label>
        <label>دقائق التأخير<input type="number" min="0" step="1" value={attendanceDraft.late_minutes} onChange={e=>setAttendanceDraft({...attendanceDraft,late_minutes:e.target.value})}/></label>
        <label className="checkbox-filter"><input type="checkbox" checked={attendanceDraft.friday_worked} onChange={e=>setAttendanceDraft({...attendanceDraft,friday_worked:e.target.checked})}/> عمل يوم الجمعة</label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length}><AdmIcon name="save" size={16} /> تسجيل / تحديث تفاصيل اليوم</button></div>
      </form>
      <div className="section-heading" style={{marginTop:24}}><div><h2>سجل الحضور التفصيلي</h2><p>ساعات العمل والإضافي والتأخير</p></div><span className="module-count">{attendance.length} سجل</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>الكود</th><th>الموظف</th><th>الحالة</th><th>ساعات العمل</th><th>إضافي</th><th>عمل الجمعة</th><th>تأخير</th></tr></thead><tbody>{attendance.filter(x=>x.work_date.startsWith(attendanceMonth)).map(x=><tr key={x.id}><td>{x.work_date}</td><td>{x.employee_code}</td><td>{x.employee_name}</td><td>{x.status}</td><td>{money(x.worked_hours)}</td><td>{money(x.overtime_hours)}</td><td>{x.friday_worked?"نعم":"لا"}</td><td>{x.late_minutes}</td></tr>)}</tbody></table>{!attendance.some(x=>x.work_date.startsWith(attendanceMonth))&&<div className="table-empty">لا توجد سجلات حضور في الشهر المحدد.</div>}</div>
    </>}
    {tab==="assignments"&&<>
      <form className="journal-form" onSubmit={submitAssignment}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={assignmentDraft.employee} onChange={value=>setAssignmentDraft({...assignmentDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>عنصر المرتب<select required value={assignmentDraft.component} onChange={e=>setAssignmentDraft({...assignmentDraft,component:e.target.value})}><option value="">اختر العنصر</option>{components.map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
        <label>قيمة خاصة للموظف<input type="number" min="0" step="0.0001" placeholder="اتركها فارغة لاستخدام القيمة الافتراضية" value={assignmentDraft.value} onChange={e=>setAssignmentDraft({...assignmentDraft,value:e.target.value})}/></label>
        <label>ساري من<input type="date" required value={assignmentDraft.effective_from} onChange={e=>setAssignmentDraft({...assignmentDraft,effective_from:e.target.value})}/></label>
        <label>ساري حتى<input type="date" value={assignmentDraft.effective_to} onChange={e=>setAssignmentDraft({...assignmentDraft,effective_to:e.target.value})}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length||!components.length}><AdmIcon name="check" size={16} /> ربط العنصر بالموظف</button></div>
      </form>
      <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>العنصر</th><th>القيمة الخاصة</th><th>من</th><th>إلى</th></tr></thead><tbody>{employeeComponents.map(x=><tr key={x.id}><td>{employees.find(e=>e.id===x.employee)?.full_name_ar||x.employee}</td><td>{x.component_name}</td><td>{x.value===null?"القيمة الافتراضية":money(x.value)}</td><td>{x.effective_from}</td><td>{x.effective_to||"مستمر"}</td></tr>)}</tbody></table>{!employeeComponents.length&&<div className="table-empty">لم يتم ربط عناصر بموظفين بعد.</div>}</div>
      <h3 style={{marginTop:24}}>سجل الراتب والزيادات السنوية</h3>
      <div className="asset-report-note">يمكن تسجيل الزيادة كنسبة مئوية أو مبلغ ثابت. يتم احتساب الراتب الجديد من الراتب الساري قبل تاريخ الزيادة، مع الاحتفاظ بكل تغيير سابق دون تعديله. لبدل منفصل عن الأساسي، أنشئ عنصرًا من نوع «استحقاق» واربطه بالموظف من شاشة عناصر الموظفين بتاريخ سريان.</div>
      <form className="journal-form" onSubmit={submitSalaryChange}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={salaryDraft.employee} onChange={value=>setSalaryDraft({...salaryDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>تاريخ السريان<input type="date" required value={salaryDraft.effective_date} onChange={e=>setSalaryDraft({...salaryDraft,effective_date:e.target.value})}/></label>
        <label>طريقة الزيادة<select value={salaryDraft.raise_mode} onChange={e=>setSalaryDraft({...salaryDraft,raise_mode:e.target.value as "percentage"|"amount"})}><option value="percentage">نسبة مئوية %</option><option value="amount">مبلغ ثابت</option></select></label>
        <label>{salaryDraft.raise_mode==="percentage"?"نسبة الزيادة %":"قيمة الزيادة" }<input type="number" min="0" step="0.01" required value={salaryDraft.raise_value} onChange={e=>setSalaryDraft({...salaryDraft,raise_value:e.target.value})}/></label>
        <label>نوع التغيير<select value={salaryDraft.change_type} onChange={e=>setSalaryDraft({...salaryDraft,change_type:e.target.value})}><option value="annual_raise">زيادة سنوية</option><option value="promotion">ترقية</option><option value="adjustment">تعديل</option></select></label>
        <label className="form-wide">سبب التغيير<input value={salaryDraft.reason} onChange={e=>setSalaryDraft({...salaryDraft,reason:e.target.value})}/></label>
        <div className="form-wide asset-report-note">الراتب قبل السريان: <strong>{money(salaryBeforeEffectiveDate)}</strong> — الراتب الجديد بعد الزيادة: <strong>{money(calculatedNewSalary)}</strong></div>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length||!salaryDraft.employee||salaryIncrease<=0}><AdmIcon name="save" size={16} /> تسجيل تغيير الراتب</button></div>
      </form>
      <div className="section-heading" style={{marginTop:20}}><div><h3>التاريخ الوظيفي للراتب</h3><p>سجلات مرتبة بتاريخ السريان، تشمل الراتب السابق والجديد</p></div><span className="module-count">{salaryHistoryRows.length} تغيير</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>تاريخ السريان</th><th>الراتب السابق</th><th>الراتب الجديد</th><th>الفرق</th><th>نوع التغيير</th><th>السبب</th><th>سجل التغيير</th></tr></thead><tbody>
        {salaryHistoryRows.map(row=><tr key={row.id}><td>{row.effective_date}</td><td>{money(row.previous_salary)}</td><td>{money(row.new_salary)}</td><td>{money(Number(row.new_salary)-Number(row.previous_salary))}</td><td>{row.change_type==="annual_raise"?"زيادة سنوية":row.change_type==="promotion"?"ترقية":"تعديل"}</td><td>{row.reason||"—"}</td><td>{row.changed_by_name || "غير مسجل في السجل القديم"}</td></tr>)}
      </tbody></table>{!salaryHistoryRows.length&&<div className="table-empty">{salaryDraft.employee?"لا يوجد سجل تغييرات لهذا الموظف.":"اختر موظفًا لعرض سجل الراتب."}</div>}</div>
    </>}
    {tab==="businessTrips"&&<>
      <div className="asset-report-note">تُسجل المأمورية بعملتها، ويُحسب المقابل بالعملة الأساسية باستخدام سعر الصرف المدخل. بعد اعتمادها يمكن إعداد سند سلفة من الخزينة ثم ترحيله وفق حدود الاعتماد المالي. عند التسوية ينشأ قيد مصروفات، وإذا كان هناك متبقٍ يُنشأ سند قبض للرد، وإذا زادت المصروفات يُنشأ سند صرف للمستحقات؛ وكل سند نقدي يُرحّل بشكل مستقل.</div>
      <div className="journal-form">
        <label>خزينة صرف سلفة المأمورية<select value={tripTreasuryAccountId} onChange={e=>setTripTreasuryAccountId(e.target.value)}><option value="">اختر الخزينة</option>{treasuryAccounts.map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar} ({x.currency_code})</option>)}</select></label>
        <label>حساب عهدة وسلف المأموريات<select value={tripReceivableAccountId} onChange={e=>setTripReceivableAccountId(e.target.value)}><option value="">اختر حساب أصل تفصيلي</option>{accounts.filter(x=>x.is_active&&!x.is_group&&x.allow_posting&&x.nature==="asset").map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
        <label>حساب مصروفات المأموريات<select value={tripExpenseAccountId} onChange={e=>setTripExpenseAccountId(e.target.value)}><option value="">اختر حساب مصروف</option>{accounts.filter(x=>x.is_active&&!x.is_group&&x.allow_posting&&x.nature==="expense").map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
        <label>حساب مستحقات الموظفين عند زيادة المصروفات<select value={tripPayableAccountId} onChange={e=>setTripPayableAccountId(e.target.value)}><option value="">اختر حساب التزام</option>{accounts.filter(x=>x.is_active&&!x.is_group&&x.allow_posting&&x.nature==="liability").map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
      </div>
      <form className="journal-form" onSubmit={async event=>{event.preventDefault();if(!businessTripDraft.employee||!businessTripDraft.currency)return;setBusy(true);setError("");setNotice("");try{await hrApi.createBusinessTrip({...businessTripDraft,employee:Number(businessTripDraft.employee),currency:Number(businessTripDraft.currency)});setNotice("تم تسجيل المأمورية وإرسالها للاعتماد.");setBusinessTripDraft(old=>({...old,destination:"",purpose:"",per_diem_rate:"0",per_diem_days:"0",expected_expenses:"0",advance_amount:"0"}));await load();}catch(reason){setError(reason instanceof Error?reason.message:"تعذر تسجيل المأمورية.");}finally{setBusy(false);}}}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={businessTripDraft.employee} onChange={value=>setBusinessTripDraft({...businessTripDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>جهة المأمورية / الوجهة<input required maxLength={180} value={businessTripDraft.destination} onChange={e=>setBusinessTripDraft({...businessTripDraft,destination:e.target.value})}/></label>
        <label>تاريخ البداية<input required type="date" value={businessTripDraft.start_date} onChange={e=>setBusinessTripDraft({...businessTripDraft,start_date:e.target.value})}/></label>
        <label>تاريخ النهاية<input required type="date" min={businessTripDraft.start_date} value={businessTripDraft.end_date} onChange={e=>setBusinessTripDraft({...businessTripDraft,end_date:e.target.value})}/></label>
        <label>العملة<select required value={businessTripDraft.currency} onChange={e=>setBusinessTripDraft({...businessTripDraft,currency:e.target.value})}><option value="">اختر العملة</option>{currencies.map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar}</option>)}</select></label>
        <label>سعر الصرف إلى العملة الأساسية<input required type="number" min="0.00000001" step="0.00000001" value={businessTripDraft.exchange_rate} onChange={e=>setBusinessTripDraft({...businessTripDraft,exchange_rate:e.target.value})}/></label>
        <label>تاريخ سعر الصرف المعتمد<input required type="date" value={businessTripDraft.exchange_rate_date} onChange={e=>setBusinessTripDraft({...businessTripDraft,exchange_rate_date:e.target.value})}/></label>
        <label>بدل اليوم<input required type="number" min="0" step="0.01" value={businessTripDraft.per_diem_rate} onChange={e=>setBusinessTripDraft({...businessTripDraft,per_diem_rate:e.target.value})}/></label>
        <label>عدد أيام البدل<input required type="number" min="0" step="0.5" value={businessTripDraft.per_diem_days} onChange={e=>setBusinessTripDraft({...businessTripDraft,per_diem_days:e.target.value})}/></label>
        <label>مصروفات متوقعة<input required type="number" min="0" step="0.01" value={businessTripDraft.expected_expenses} onChange={e=>setBusinessTripDraft({...businessTripDraft,expected_expenses:e.target.value})}/></label>
        <label>سلفة مطلوبة<input required type="number" min="0" step="0.01" value={businessTripDraft.advance_amount} onChange={e=>setBusinessTripDraft({...businessTripDraft,advance_amount:e.target.value})}/></label>
        <label className="form-wide">الغرض من المأمورية<textarea required value={businessTripDraft.purpose} onChange={e=>setBusinessTripDraft({...businessTripDraft,purpose:e.target.value})}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length}><AdmIcon name="check" size={16} /> تسجيل وإرسال للاعتماد</button></div>
      </form>
      <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>الوجهة</th><th>الفترة</th><th>العملة</th><th>البدل اليومي</th><th>المتوقع</th><th>المتوقع بالعملة الأساسية</th><th>السلفة</th><th>السلفة بالعملة الأساسية</th><th>المصروف الفعلي</th><th>الفرق</th><th>قيد التسوية</th><th>سند الرد/الصرف</th><th>الحالة والإجراء</th></tr></thead><tbody>
        {businessTrips.map(x=><tr key={x.id}><td>{x.employee_name}</td><td>{x.destination}</td><td>{x.start_date} — {x.end_date}</td><td>{x.currency_code}</td><td>{money(x.per_diem_total)}</td><td>{money(x.expected_total)}</td><td>{money(x.expected_total_base)}</td><td>{money(x.advance_amount)}</td><td>{money(x.advance_amount_base)}</td><td>{x.actual_expenses===null?"—":money(x.actual_expenses)}</td><td>{x.settlement_difference===null?"—":money(x.settlement_difference)}</td><td>{x.settlement_journal_number||"—"}</td><td>{x.settlement_cash_transaction_status==="posted"?"مرحّل":x.settlement_cash_transaction_status==="draft"?"مسودة": "—"}{x.settlement_cash_transaction_status==="draft"&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.postBusinessTripSettlementCash(x.id),"تم ترحيل سند التسوية النقدي.")}><AdmIcon name="check" size={16} /> ترحيل السند</button>}</td><td>{x.status==="pending"?"بانتظار الاعتماد":x.status==="approved"?"معتمدة":x.status==="rejected"?"مرفوضة":"تمت التسوية"}{x.status==="pending"&&<div className="form-actions"><button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.approveBusinessTrip(x.id),"تم اعتماد المأمورية.")}><AdmIcon name="check" size={16} /> اعتماد</button><button type="button" className="subtle-button" disabled={busy} onClick={()=>{if(window.confirm("هل تريد رفض المأمورية؟"))void action(()=>hrApi.rejectBusinessTrip(x.id),"تم رفض المأمورية.");}}><AdmIcon name="close" size={16} /> رفض</button></div>}{x.status==="approved"&&x.advance_amount!=="0.0000"&&!x.advance_transaction_id&&<button type="button" className="subtle-button" disabled={busy||!tripTreasuryAccountId||!tripReceivableAccountId} onClick={()=>void action(()=>hrApi.prepareBusinessTripAdvance(x.id,{treasury_account_id:Number(tripTreasuryAccountId),receivable_account_id:Number(tripReceivableAccountId),transaction_date:new Date().toISOString().slice(0,10)}),"تم إعداد سند السلفة كمسودة في الخزينة. إذا تجاوز حد الاعتماد المالي، اعتمد الطلب من شاشة الموافقات ثم ارجع لترحيله.")}>إعداد سند السلفة</button>}{x.advance_transaction_status==="draft"&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.postBusinessTripAdvance(x.id),"تم ترحيل سند السلفة وصرفها من الخزينة.")}><AdmIcon name="check" size={16} /> ترحيل وصرف السلفة</button>}{x.advance_transaction_status==="posted"&&<span>السلفة مصروفة — قيد {x.advance_journal_number||"مرحّل"}</span>}{x.status==="approved"&&(x.advance_amount==="0.0000"||x.advance_transaction_status==="posted")&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>{const amount=window.prompt("أدخل إجمالي المصروفات الفعلية بنفس عملة المأمورية:");if(amount===null)return;const settlementDate=window.prompt("تاريخ التسوية YYYY-MM-DD:",new Date().toISOString().slice(0,10));if(!settlementDate)return;const note=window.prompt("ملاحظات أو مرجع الإيصالات:","")??"";void action(()=>hrApi.settleBusinessTrip(x.id,{actual_expenses:amount,settlement_date:settlementDate,settlement_note:note,expense_account_id:tripExpenseAccountId?Number(tripExpenseAccountId):undefined,payable_account_id:tripPayableAccountId?Number(tripPayableAccountId):undefined,settlement_treasury_account_id:tripTreasuryAccountId?Number(tripTreasuryAccountId):undefined}),"تم إنشاء قيد التسوية وأي سند نقدي مطلوب.");}}>تسجيل التسوية</button>}</td></tr>)}
      </tbody></table>{!businessTrips.length&&<div className="table-empty">لا توجد مأموريات عمل مسجلة.</div>}</div>
    </>}
    {tab==="discipline"&&<>
      <div className="asset-report-note">سجل موثق للتنبيهات والإنذارات والتحقيقات والخصومات والإيقاف. كل إجراء جديد ينتظر اعتماد مدير آخر، ولا يستطيع منشئه اعتماد الإجراء بنفسه. الخصم المالي المعتمد يُدرج مرة واحدة في دورة المرتبات التي تشمل تاريخ السريان؛ وإذا لم تحدد تاريخ السريان يُستخدم تاريخ الواقعة. الإجراءات المعلقة أو المرفوضة لا تؤثر على المرتب.</div>
      <form className="journal-form" onSubmit={async event=>{event.preventDefault();if(!disciplineDraft.employee)return;setBusy(true);setError("");try{await hrApi.createDisciplinaryAction({...disciplineDraft,employee:Number(disciplineDraft.employee),deduction_amount:disciplineDraft.kind==="deduction"?disciplineDraft.deduction_amount:"0",effective_from:disciplineDraft.effective_from||null,effective_to:disciplineDraft.effective_to||null});setNotice("تم تسجيل الإجراء وإرساله للاعتماد.");setDisciplineDraft(old=>({...old,reason:"",employee_response:"",reference:"",deduction_amount:"0"}));await load();}catch(reason){setError(reason instanceof Error?reason.message:"تعذر تسجيل الإجراء التأديبي.");}finally{setBusy(false);}}}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={disciplineDraft.employee} onChange={value=>setDisciplineDraft({...disciplineDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>نوع الإجراء<select value={disciplineDraft.kind} onChange={e=>setDisciplineDraft({...disciplineDraft,kind:e.target.value as HrDisciplinaryAction["kind"],deduction_amount:"0"})}><option value="verbal_warning">تنبيه شفهي</option><option value="written_warning">إنذار كتابي</option><option value="investigation">إحالة للتحقيق</option><option value="deduction">خصم</option><option value="suspension">إيقاف عن العمل</option></select></label>
        <label>تاريخ الواقعة<input type="date" required value={disciplineDraft.incident_date} onChange={e=>setDisciplineDraft({...disciplineDraft,incident_date:e.target.value})}/></label>
        <label>رقم المحضر أو المرجع<input value={disciplineDraft.reference} onChange={e=>setDisciplineDraft({...disciplineDraft,reference:e.target.value})}/></label>
        {disciplineDraft.kind==="deduction"&&<><label>قيمة الخصم<input type="number" min="0.01" step="0.01" required value={disciplineDraft.deduction_amount} onChange={e=>setDisciplineDraft({...disciplineDraft,deduction_amount:e.target.value})}/></label><label>تاريخ سريان الخصم (اختياري)<input type="date" value={disciplineDraft.effective_from} onChange={e=>setDisciplineDraft({...disciplineDraft,effective_from:e.target.value})}/></label></>}
        {disciplineDraft.kind==="suspension"&&<><label>بداية الإيقاف<input type="date" value={disciplineDraft.effective_from} onChange={e=>setDisciplineDraft({...disciplineDraft,effective_from:e.target.value})}/></label><label>نهاية الإيقاف<input type="date" value={disciplineDraft.effective_to} onChange={e=>setDisciplineDraft({...disciplineDraft,effective_to:e.target.value})}/></label></>}
        <label className="form-wide">سبب الإجراء وملخص الواقعة<textarea required value={disciplineDraft.reason} onChange={e=>setDisciplineDraft({...disciplineDraft,reason:e.target.value})}/></label>
        <label className="form-wide">رد الموظف أو دفاعه<textarea value={disciplineDraft.employee_response} onChange={e=>setDisciplineDraft({...disciplineDraft,employee_response:e.target.value})}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length}>تسجيل وإرسال للاعتماد</button></div>
      </form>
      <div className="data-table-wrap"><table><thead><tr><th>التاريخ</th><th>الموظف</th><th>الإجراء</th><th>القيمة</th><th>السبب</th><th>الحالة</th><th>أنشأ الجزاء</th><th>اتخذ القرار</th><th>وقت القرار</th><th>القرار</th></tr></thead><tbody>
        {disciplinaryActions.map(x=><tr key={x.id}><td>{x.incident_date}</td><td>{x.employee_name||employees.find(e=>e.id===x.employee)?.full_name_ar||x.employee}</td><td>{{verbal_warning:"تنبيه شفهي",written_warning:"إنذار كتابي",investigation:"تحقيق",deduction:"خصم",suspension:"إيقاف"}[x.kind]}</td><td>{x.kind==="deduction"?money(x.deduction_amount):"—"}</td><td>{x.reason}</td><td>{{pending:"بانتظار الاعتماد",approved:"معتمد",rejected:"مرفوض"}[x.status]}</td><td>{x.created_by_name || "غير مسجل في السجل القديم"}</td><td>{x.decided_by_name || "—"}</td><td>{x.decided_at ? new Date(x.decided_at).toLocaleString("ar-EG") : "—"}</td><td>{x.status==="pending"?<div className="form-actions"><button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.approveDisciplinaryAction(x.id),"تم اعتماد الإجراء.")}>اعتماد</button><button type="button" className="subtle-button" disabled={busy} onClick={()=>{if(window.confirm("هل تريد رفض الإجراء؟"))void action(()=>hrApi.rejectDisciplinaryAction(x.id),"تم رفض الإجراء.");}}>رفض</button></div>:x.decided_at?new Date(x.decided_at).toLocaleDateString("ar-EG"):"—"}</td></tr>)}
      </tbody></table>{!disciplinaryActions.length&&<div className="table-empty">لا توجد إجراءات تأديبية مسجلة.</div>}</div>
    </>}
    {tab==="leaves"&&<>
      <h3>أرصدة الإجازات</h3>
      <p className="asset-report-note">أدخل رصيد أول المدة والاستحقاق السنوي والترحيل والتسويات. الأيام المستخدمة تُحسب تلقائيًا من الإجازات المعتمدة، ولا تُخصم يدويًا هنا.</p>
      <form className="journal-form" onSubmit={submitLeaveBalance}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={leaveBalanceDraft.employee} onChange={value=>setLeaveBalanceDraft({...leaveBalanceDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>نوع الرصيد<select value={leaveBalanceDraft.kind} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,kind:e.target.value as HrLeaveBalance["kind"]})}><option value="annual">سنوية</option><option value="sick">مرضية</option><option value="emergency">عارضة</option><option value="unpaid">بدون راتب</option></select></label>
        <label>السنة<input type="number" min="2000" max="2200" required value={leaveBalanceDraft.year} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,year:e.target.value})}/></label>
        <label>رصيد أول المدة (يوم)<input type="number" min="0" step="0.01" required value={leaveBalanceDraft.opening_days} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,opening_days:e.target.value})}/></label>
        <label>الاستحقاق خلال السنة (يوم)<input type="number" min="0" step="0.01" required value={leaveBalanceDraft.accrued_days} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,accrued_days:e.target.value})}/></label>
        <label>الترحيل من سنوات سابقة (يوم)<input type="number" min="0" step="0.01" required value={leaveBalanceDraft.carryover_days} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,carryover_days:e.target.value})}/></label>
        <label>تسوية (+ / - يوم)<input type="number" step="0.01" required value={leaveBalanceDraft.adjustment_days} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,adjustment_days:e.target.value})}/></label>
        <label>ملاحظات التسوية<input value={leaveBalanceDraft.notes} onChange={e=>setLeaveBalanceDraft({...leaveBalanceDraft,notes:e.target.value})}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length||!leaveBalanceDraft.employee}>حفظ الرصيد</button></div>
      </form>
      <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>النوع</th><th>السنة</th><th>أول المدة</th><th>الاستحقاق</th><th>الترحيل</th><th>التسوية</th><th>المستخدم</th><th>المتاح</th></tr></thead><tbody>{leaveBalances.map(x=><tr key={x.id}><td>{x.employee_name}</td><td>{x.kind}</td><td>{x.year}</td><td>{x.opening_days}</td><td>{x.accrued_days}</td><td>{x.carryover_days}</td><td>{x.adjustment_days}</td><td>{x.used_days}</td><td><strong>{x.available_days}</strong></td></tr>)}</tbody></table>{!leaveBalances.length&&<div className="table-empty">لا توجد أرصدة إجازات مسجلة.</div>}</div>
      <h3 style={{marginTop:28}}>طلبات الإجازات</h3>
      <form className="journal-form" onSubmit={submitLeave}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={leaveDraft.employee} onChange={value=>setLeaveDraft({...leaveDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>نوع الإجازة<select value={leaveDraft.kind} onChange={e=>setLeaveDraft({...leaveDraft,kind:e.target.value as HrLeaveRequest["kind"]})}><option value="annual">سنوية</option><option value="sick">مرضية</option><option value="emergency">عارضة</option><option value="unpaid">بدون راتب</option></select></label>
        <label>من تاريخ<input type="date" required value={leaveDraft.start_date} onChange={e=>setLeaveDraft({...leaveDraft,start_date:e.target.value})}/></label>
        <label>إلى تاريخ<input type="date" required value={leaveDraft.end_date} onChange={e=>setLeaveDraft({...leaveDraft,end_date:e.target.value})}/></label>
        <label>عدد الأيام<input type="number" min="0.5" step="0.5" value={leaveDraft.days} onChange={e=>setLeaveDraft({...leaveDraft,days:e.target.value})}/></label>
        <label>السبب<input value={leaveDraft.reason} onChange={e=>setLeaveDraft({...leaveDraft,reason:e.target.value})}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length}>تسجيل طلب الإجازة</button></div>
      </form>
      <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>النوع</th><th>الفترة</th><th>الأيام</th><th>الحالة</th><th>أنشأ الطلب</th><th>اعتمد / رفض</th><th>وقت القرار</th><th></th></tr></thead><tbody>{leaveRequests.map(x=><tr key={x.id}><td>{x.employee_name}</td><td>{x.kind}</td><td>{x.start_date} — {x.end_date}</td><td>{x.days}</td><td>{x.status}</td><td>{x.created_by_name || "غير مسجل في السجل القديم"}</td><td>{x.approved_by_name || "—"}</td><td>{x.approved_at ? new Date(x.approved_at).toLocaleString("ar-EG") : "—"}</td><td>{x.status==="pending"&&<div className="form-actions"><button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.approveLeave(x.id),"تم اعتماد الإجازة.")}>اعتماد</button><button type="button" className="subtle-button" disabled={busy} onClick={()=>{if(window.confirm("هل تريد رفض طلب الإجازة؟")) void action(()=>hrApi.rejectLeave(x.id),"تم رفض طلب الإجازة.");}}>رفض</button></div>}</td></tr>)}</tbody></table>{!leaveRequests.length&&<div className="table-empty">لا توجد طلبات إجازة.</div>}</div>
    </>}
    {tab==="loans"&&<>      <h3 style={{marginTop:24}}>السلف وجدول الأقساط</h3>
      <form className="journal-form" onSubmit={submitLoan}>
        <label>الموظف<SearchableSelect required ariaLabel="الموظف" placeholder="اختر الموظف" value={loanDraft.employee} onChange={value=>setLoanDraft({...loanDraft,employee:value})} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} /></label>
        <label>رقم السلفة<input required value={loanDraft.reference} onChange={e=>setLoanDraft({...loanDraft,reference:e.target.value})}/></label>
        <label>تاريخ السلفة<input type="date" required value={loanDraft.issue_date} onChange={e=>setLoanDraft({...loanDraft,issue_date:e.target.value})}/></label>
        <label>أول قسط<input type="date" required value={loanDraft.first_due_date} onChange={e=>setLoanDraft({...loanDraft,first_due_date:e.target.value})}/></label>
        <label>حساب ذمم سلف الموظفين<select required value={loanDraft.receivable_account} onChange={e=>setLoanDraft({...loanDraft,receivable_account:e.target.value})}><option value="">اختر حساب أصل</option>{accounts.filter(a=>a.nature==="asset"&&a.is_active&&!a.is_group&&a.allow_posting).map(a=><option key={a.id} value={a.id}>{a.code} — {a.name_ar}</option>)}</select></label>
        <label>قيمة السلفة<input type="number" min="0.01" step="0.01" value={loanDraft.principal} onChange={e=>setLoanDraft({...loanDraft,principal:e.target.value})}/></label>
        <label>عدد الأقساط<input type="number" min="1" step="1" value={loanDraft.installment_count} onChange={e=>setLoanDraft({...loanDraft,installment_count:e.target.value})}/></label>
        <label>قيمة القسط<input type="number" min="0.01" step="0.01" value={loanDraft.installment_amount} onChange={e=>setLoanDraft({...loanDraft,installment_amount:e.target.value})}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!employees.length}>إنشاء السلفة وجدول الأقساط</button></div>
      </form>
      <label style={{maxWidth:360,marginTop:14}}>الخزينة أو البنك لصرف السلفة<select value={loanDisbursementAccount} onChange={e=>setLoanDisbursementAccount(e.target.value)}><option value="">اختر حساب الخزينة</option>{treasuryAccounts.map(account=><option key={account.id} value={account.id}>{account.code} — {account.name_ar} ({account.currency_code})</option>)}</select></label>
      <div className="data-table-wrap"><table><thead><tr><th>رقم السلفة</th><th>الموظف</th><th>الأصل</th><th>الرصيد</th><th>قيمة القسط</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>{loans.map(x=><tr key={x.id}><td>{x.reference}</td><td>{x.employee_name}</td><td>{money(x.principal)}</td><td>{money(x.outstanding_balance)}</td><td>{money(x.installment_amount)}</td><td>{{draft:"مسودة",pending:"بانتظار الاعتماد",active:"سارية",settled:"مسددة",suspended:"موقوفة"}[x.status] || x.status}</td><td>{(x.status==="draft"||x.status==="pending") ? <button type="button" className="subtle-button" disabled={busy||(x.status==="draft"&&!loanDisbursementAccount)} onClick={()=>void disburseLoan(x.id)}>{x.status==="pending"?"إعادة محاولة الصرف":"صرف السلفة"}</button> : x.disbursement_transaction ? "تم الصرف" : "—"}</td></tr>)}</tbody></table>{!loans.length&&<div className="table-empty">لا توجد سلف مسجلة.</div>}</div>
    </>}
    {tab==="rules"&&<>
      <div className="asset-report-note">{country === "SA" ? "النظام السعودي: لا توجد ضريبة دخل على راتب الموظف. تُستخدم هذه الشاشة لإعداد اشتراكات التأمينات الاجتماعية GOSI فقط. لا تعتمد نسبًا موحدة قبل تحديد فئة اشتراك كل موظف." : "النظام المصري: تُسجل شرائح ضريبة المرتبات السنوية والتأمينات الاجتماعية كلٌ حسب تاريخ سريانه. أدخل القيم المعتمدة من المستندات الرسمية؛ لا يستخدم المحرك قواعد ضريبية ناقصة."}</div>
      <form className="journal-form" onSubmit={submitRuleSet}>
        <label>اسم مجموعة القواعد<input required value={ruleSetDraft.name} onChange={e=>setRuleSetDraft({...ruleSetDraft,name:e.target.value})}/></label>
        <label>الدولة<input readOnly value={country==="SA"?"السعودية":"مصر"}/></label>
        <label>تاريخ السريان<input type="date" required value={ruleSetDraft.effective_from} onChange={e=>setRuleSetDraft({...ruleSetDraft,effective_from:e.target.value})}/></label>
        <label>تاريخ الانتهاء<input type="date" value={ruleSetDraft.effective_to} onChange={e=>setRuleSetDraft({...ruleSetDraft,effective_to:e.target.value})}/></label>
        <label>سن التقاعد المعتمد<select value={ruleSetDraft.retirement_age} onChange={e=>setRuleSetDraft({...ruleSetDraft,retirement_age:e.target.value})}><option value="60">60 سنة</option><option value="61">61 سنة</option></select></label>
        <label>مقسم اليوم الشهري<input type="number" min="1" step="1" required value={ruleSetDraft.monthly_daily_divisor} onChange={e=>setRuleSetDraft({...ruleSetDraft,monthly_daily_divisor:e.target.value})}/></label>
        <label>{country === "SA" ? "الحد الأدنى لأجر الاشتراك في GOSI" : "الحد الأدنى لأجر الاشتراك التأميني"}<input type="number" min="0" step="0.01" required value={ruleSetDraft.min_base} onChange={e=>setRuleSetDraft({...ruleSetDraft,min_base:e.target.value})}/></label>
        <label>{country === "SA" ? "الحد الأعلى لأجر الاشتراك في GOSI" : "الحد الأقصى لأجر الاشتراك التأميني"}<input type="number" min="0" step="0.01" required value={ruleSetDraft.max_base} onChange={e=>setRuleSetDraft({...ruleSetDraft,max_base:e.target.value})}/></label>
        <label>{country === "SA" ? "حصة المشترك من GOSI %" : "حصة الموظف من التأمينات %"}<input type="number" min="0" max="100" step="0.0001" required value={ruleSetDraft.employee_rate} onChange={e=>setRuleSetDraft({...ruleSetDraft,employee_rate:e.target.value})}/></label>
        <label>{country === "SA" ? "حصة صاحب العمل من GOSI %" : "حصة الشركة من التأمينات %"}<input type="number" min="0" max="100" step="0.0001" required value={ruleSetDraft.employer_rate} onChange={e=>setRuleSetDraft({...ruleSetDraft,employer_rate:e.target.value})}/></label>
        {country === "EG" && <>
          <label>الإعفاء الضريبي السنوي المصري<input type="number" min="0" step="0.01" required value={ruleSetDraft.annual_personal_exemption} onChange={e=>setRuleSetDraft({...ruleSetDraft,annual_personal_exemption:e.target.value})}/></label>
          <div className="form-wide tax-bracket-editor">
            <div className="section-heading"><div><h3>شرائح ضريبة المرتبات السنوية</h3><p>أدخل حد كل شريحة ونسبتها؛ اترك الحد فارغًا للشريحة المفتوحة الأخيرة</p></div><button type="button" className="subtle-button" onClick={addTaxBracket}>إضافة شريحة</button></div>
            <div className="data-table-wrap"><table><thead><tr><th>الحد الأعلى للدخل السنوي</th><th>النسبة %</th><th>الإجراء</th></tr></thead><tbody>
              {taxBracketRows.map((row,index)=><tr key={index}>
                <td><input type="number" min="0" step="1" placeholder="مفتوحة" value={row.up_to} onChange={e=>updateTaxBracket(index,"up_to",e.target.value)}/></td>
                <td><input type="number" min="0" max="100" step="0.01" value={row.rate} onChange={e=>updateTaxBracket(index,"rate",e.target.value)}/></td>
                <td><button type="button" className="subtle-button" disabled={taxBracketRows.length<=1} onClick={()=>removeTaxBracket(index)}>حذف</button></td>
              </tr>)}
            </tbody></table></div>
            <p className="asset-report-note">لا تعتمد الشرائح قبل مطابقتها مع أحدث نموذج رسمي من مصلحة الضرائب المصرية. تُحفظ مع تاريخ بداية ونهاية السريان.</p>
            <a href="https://eta.gov.eg/ar/payroll-forms" target="_blank" rel="noreferrer">فتح نماذج ضريبة المرتبات الرسمية لدى مصلحة الضرائب</a>
          </div>
        </>}
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy||!country}>حفظ مجموعة القواعد</button></div>
      </form>
      <div className="data-table-wrap"><table><thead><tr><th>الاسم</th><th>الدولة</th><th>من</th><th>إلى</th><th>الحالة</th></tr></thead><tbody>{ruleSets.map(x=><tr key={x.id}><td>{x.name}</td><td>{x.country === "SA" ? "السعودية" : "مصر"}</td><td>{x.effective_from}</td><td>{x.effective_to||"مستمرة"}</td><td>{x.is_active?"نشطة":"غير نشطة"}</td></tr>)}</tbody></table>{!ruleSets.length&&<div className="table-empty">لا توجد مجموعات قواعد محفوظة.</div>}</div>
    </>}
    {tab==="salaryIncreases"&&<section className="report-drilldown">
      <div className="section-heading"><div><h2>قرارات الزيادة الجماعية</h2><p>حدد نطاق الموظفين ونوع الزيادة وشهر السريان، ثم اعرض المعاينة قبل الاعتماد والتطبيق. الزيادة تسري على الشهر كاملًا ولا تغيّر كشوف أو قيود الشهور السابقة.</p></div></div>
      {["admin","accountant","hr_manager","payroll_officer"].includes(membershipRole||"")&&<form className="journal-form" onSubmit={async event=>{
        event.preventDefault();if(!companyId)return;
        setBusy(true);setError("");setNotice("");setSalaryIncreasePreview(null);
        try{
          await hrApi.createSalaryIncreaseDecision({
            company:companyId,number:salaryIncreaseDraft.number,issued_on:salaryIncreaseDraft.issued_on,
            effective_month:salaryIncreaseDraft.effective_month,method:salaryIncreaseDraft.method,
            value:salaryIncreaseDraft.value,scope:salaryIncreaseDraft.scope,
            department:salaryIncreaseDraft.department?Number(salaryIncreaseDraft.department):null,
            employee_ids:salaryIncreaseDraft.employee_ids,excluded_employee_ids:salaryIncreaseDraft.excluded_employee_ids,
            reason:salaryIncreaseDraft.reason,notes:salaryIncreaseDraft.notes,
          });
          setNotice("تم إنشاء قرار الزيادة كمسودة. اعرض المعاينة ثم اعتمده قبل التطبيق.");
          setSalaryIncreaseDraft(old=>({...old,number:"",value:"0",employee_ids:[],excluded_employee_ids:[],reason:"",notes:""}));
          await load();
        }catch(reason){setError(reason instanceof Error?reason.message:"تعذر إنشاء قرار الزيادة.");}
        finally{setBusy(false);}
      }}>
        <label>رقم القرار<input required value={salaryIncreaseDraft.number} onChange={e=>setSalaryIncreaseDraft(old=>({...old,number:e.target.value}))}/></label>
        <label>تاريخ إصدار القرار<input required type="date" value={salaryIncreaseDraft.issued_on} onChange={e=>setSalaryIncreaseDraft(old=>({...old,issued_on:e.target.value}))}/></label>
        <label>شهر سريان الزيادة<input required type="date" value={salaryIncreaseDraft.effective_month} onChange={e=>setSalaryIncreaseDraft(old=>({...old,effective_month:e.target.value.slice(0,7)+"-01"}))}/></label>
        <label>نوع الزيادة<select value={salaryIncreaseDraft.method} onChange={e=>setSalaryIncreaseDraft(old=>({...old,method:e.target.value as "percentage"|"fixed"}))}><option value="percentage">نسبة مئوية من الأساسي</option><option value="fixed">مبلغ ثابت يضاف للأساسي</option></select></label>
        <label>قيمة الزيادة<input required type="number" min="0.0001" step="0.0001" value={salaryIncreaseDraft.value} onChange={e=>setSalaryIncreaseDraft(old=>({...old,value:e.target.value}))}/></label>
        <label>نطاق التطبيق<select value={salaryIncreaseDraft.scope} onChange={e=>setSalaryIncreaseDraft(old=>({...old,scope:e.target.value as HrSalaryIncreaseDecision["scope"]}))}><option value="all">كل الموظفين</option><option value="permanent">المثبتون فقط</option><option value="comprehensive_reward">المكافأة الشاملة</option><option value="temporary">المؤقتون فقط</option><option value="department">قسم محدد</option><option value="selected">موظفون محددون</option></select></label>
        {salaryIncreaseDraft.scope==="department"&&<label>القسم<SearchableSelect required ariaLabel="القسم" placeholder="اختر القسم" value={salaryIncreaseDraft.department} onChange={value=>setSalaryIncreaseDraft(old=>({...old,department:value}))} options={Array.from(new Map(employees.filter(employee=>employee.department).map(employee=>[employee.department!,{value:String(employee.department),label:employee.department_name||String(employee.department)}])).values())}/></label>}
        {salaryIncreaseDraft.scope==="selected"&&<label className="form-wide">الموظفون المحددون<SearchableMultiSelect required values={salaryIncreaseDraft.employee_ids.map(String)} onChange={values=>setSalaryIncreaseDraft(old=>({...old,employee_ids:values.map(Number)}))} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} placeholder="ابحث وحدد الموظفين"/></label>}
        <label className="form-wide">استثناء موظفين (اختياري)<SearchableMultiSelect values={salaryIncreaseDraft.excluded_employee_ids.map(String)} onChange={values=>setSalaryIncreaseDraft(old=>({...old,excluded_employee_ids:values.map(Number)}))} options={employees.map(employee=>({value:String(employee.id),label:employee.full_name_ar,description:employee.code}))} placeholder="ابحث وحدد الموظفين المستثنين"/></label>
        <label className="form-wide">سبب الزيادة<input required value={salaryIncreaseDraft.reason} onChange={e=>setSalaryIncreaseDraft(old=>({...old,reason:e.target.value}))}/></label>
        <label className="form-wide">ملاحظات<textarea value={salaryIncreaseDraft.notes} onChange={e=>setSalaryIncreaseDraft(old=>({...old,notes:e.target.value}))}/></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy}>حفظ كمسودة</button></div>
      </form>}
      <div className="data-table-wrap"><table><thead><tr><th>رقم القرار</th><th>شهر السريان</th><th>النطاق</th><th>الزيادة</th><th>الحالة</th><th>المسؤولون</th><th>الإجراءات</th></tr></thead><tbody>
        {salaryIncreaseDecisions.map(d=><tr key={d.id}><td>{d.number}</td><td>{d.effective_month}</td><td>{{all:"كل الموظفين",permanent:"المثبتون",comprehensive_reward:"المكافأة الشاملة",temporary:"المؤقتون",department:"قسم",selected:"موظفون محددون"}[d.scope]}</td><td>{d.method==="percentage"?d.value+"%":money(d.value)}</td><td>{d.status==="draft"?"مسودة":d.status==="approved"?"معتمد":"مطبق"}</td><td><details><summary>عرض المسؤولين</summary><div className="aging-invoice-list"><div><span>أنشأ</span><strong>{d.created_by_name||"—"}</strong></div><div><span>اعتمد</span><strong>{d.approved_by_name||"—"}</strong></div><div><span>طبق</span><strong>{d.applied_by_name||"—"}</strong></div></div></details></td><td style={{display:"flex",gap:6,flexWrap:"wrap"}}>
          {d.status!=="applied"&&<button type="button" className="subtle-button" disabled={busy} onClick={async()=>{setBusy(true);setError("");try{setSalaryIncreasePreview(await hrApi.previewSalaryIncreaseDecision(d.id));}catch(reason){setError(reason instanceof Error?reason.message:"تعذرت معاينة القرار.");}finally{setBusy(false);}}}>معاينة</button>}
          {d.status==="draft"&&["admin","hr_manager"].includes(membershipRole||"")&&<button type="button" className="subtle-button" disabled={busy} onClick={async()=>{setBusy(true);setError("");try{const result=await hrApi.approveSalaryIncreaseDecision(d.id);setSalaryIncreasePreview(result.preview);setNotice("تم اعتماد القرار. أصبح جاهزًا للتطبيق.");await load();}catch(reason){setError(reason instanceof Error?reason.message:"تعذر اعتماد القرار.");}finally{setBusy(false);}}}>اعتماد</button>}
          {d.status==="approved"&&["admin","hr_manager"].includes(membershipRole||"")&&<button type="button" className="primary-button" disabled={busy} onClick={async()=>{if(!window.confirm("سيتم تسجيل الزيادة في تاريخ الرواتب. لن تتغير كشوف أو قيود مرتبات سابقة. هل تريد التطبيق؟"))return;setBusy(true);setError("");try{await hrApi.applySalaryIncreaseDecision(d.id);setSalaryIncreasePreview(null);setNotice("تم تطبيق قرار الزيادة وحفظ أثره التاريخي.");await load();}catch(reason){setError(reason instanceof Error?reason.message:"تعذر تطبيق القرار.");}finally{setBusy(false);}}}>تطبيق الزيادة</button>}
        </td></tr>)}
      </tbody></table>{!salaryIncreaseDecisions.length&&<div className="table-empty">لا توجد قرارات زيادة مسجلة.</div>}</div>
      {salaryIncreasePreview&&<section className="report-drilldown" style={{marginTop:20}}><div className="section-heading"><div><h3>معاينة القرار رقم {salaryIncreasePreview.decision_id}</h3><p>شهر السريان: {salaryIncreasePreview.effective_month} · عدد الموظفين: {salaryIncreasePreview.employee_count} · إجمالي الزيادة الشهرية: {money(salaryIncreasePreview.total_increase_cost)}</p></div><button type="button" className="subtle-button" onClick={()=>setSalaryIncreasePreview(null)}>إغلاق المعاينة</button></div><div className="data-table-wrap"><table><thead><tr><th>كود الموظف</th><th>اسم الموظف</th><th>القسم</th><th>الأساسي السابق</th><th>قيمة الزيادة</th><th>الأساسي الجديد</th></tr></thead><tbody>{salaryIncreasePreview.employees.map(row=><tr key={row.employee_id}><td>{row.employee_code}</td><td>{row.employee_name}</td><td>{row.department||"—"}</td><td>{money(row.previous_salary)}</td><td>{money(row.increase_amount)}</td><td><strong>{money(row.new_salary)}</strong></td></tr>)}</tbody></table></div></section>}
    </section>}
    {tab==="payroll"&&<>
      <form className="journal-form" onSubmit={submitCycle}>
        <label>بداية الفترة<input required type="date" value={cycleDraft.period_start} onChange={e=>setCycleDraft({...cycleDraft,period_start:e.target.value})}/></label>
        <label>نهاية الفترة<input required type="date" value={cycleDraft.period_end} onChange={e=>setCycleDraft({...cycleDraft,period_end:e.target.value})}/></label>
        <label>تاريخ الصرف<input required type="date" value={cycleDraft.payment_date} onChange={e=>setCycleDraft({...cycleDraft,payment_date:e.target.value})}/></label>
        <label>مجموعة القواعد القانونية<select value={cycleDraft.rule_set} onChange={e=>setCycleDraft({...cycleDraft,rule_set:e.target.value})}><option value="">بدون مجموعة (للعناصر غير القانونية فقط)</option>{ruleSets.filter(x=>x.is_active).map(x=><option key={x.id} value={x.id}>{x.name} · {x.effective_from}</option>)}</select></label>
        <label>حساب الصرف (للاستخدام بعد الترحيل)<select value={paymentAccountId} onChange={e=>setPaymentAccountId(e.target.value)}><option value="">اختر البنك أو الخزينة</option>{treasuryAccounts.map(x=><option key={x.id} value={x.id}>{x.code} — {x.name_ar} ({x.currency_code})</option>)}</select></label>
        <div className="form-actions form-wide"><button className="primary-button" disabled={busy}>إنشاء دورة جديدة</button></div>
      </form>
      <div className="section-heading" style={{marginTop:24}}><div><h2>دورات المرتبات</h2><p>لا يتم إنشاء قيود أو صرف أموال في هذه المرحلة قبل استكمال المراجعة المحاسبية</p></div><span className="module-count">{cycles.length} دورة</span></div>
      <div className="data-table-wrap"><table><thead><tr><th>الفترة</th><th>تاريخ الصرف</th><th>عدد الموظفين</th><th>الحالة</th><th>المسؤوليات</th><th>الإجراءات</th></tr></thead><tbody>
        {cycles.map(c=><tr key={c.id}><td>{c.period_start} — {c.period_end}</td><td>{c.payment_date}</td><td>{c.results_count}</td><td><span className="status-pill">{cycleLabels[c.status]||c.status}</span></td><td><details><summary>عرض المسؤولين</summary><div className="aging-invoice-list"><div><span>أنشأ الدورة</span><strong>{c.created_by_name || "غير مسجل"}</strong></div><div><span>احتسب</span><strong>{c.calculated_by_name || "—"}</strong></div><div><span>أرسل للمراجعة</span><strong>{c.reviewed_by_name || "—"}</strong></div><div><span>اعتمد</span><strong>{c.approved_by_name || "—"}</strong></div><div><span>رحّل محاسبيًا</span><strong>{c.posted_by_name || "—"}</strong></div><div><span>أعد الصرف</span><strong>{c.payment_prepared_by_name || "—"}</strong></div><div><span>أكد الصرف</span><strong>{c.paid_by_name || "—"}</strong></div></div></details></td><td style={{display:"flex",gap:6,flexWrap:"wrap"}}><DocumentAuditHistoryButton companyId={companyId} documentId={c.id} documentType="hr.payrollcycle" />
          {["draft","calculated","review"].includes(c.status)&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.calculatePayroll(c.id),"تم احتساب الدورة. راجع النتائج قبل إرسالها للاعتماد.")}>احتساب</button>}
          {c.status==="calculated"&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.sendPayrollToReview(c.id),"تم إرسال الدورة للمراجعة.")}>إرسال للمراجعة</button>}
          {c.status==="review"&&<button type="button" className="subtle-button" disabled={busy} onClick={()=>void action(()=>hrApi.approvePayroll(c.id),"تم اعتماد الدورة.")}>اعتماد</button>}
          {c.status==="approved"&&<button type="button" className="primary-button" disabled={busy} onClick={()=>void action(()=>hrApi.postPayroll(c.id),"تم ترحيل استحقاق المرتبات محاسبيًا لكل فرع.")}>ترحيل محاسبي</button>}
          {c.status==="posted"&&<button type="button" className="primary-button" disabled={busy||!paymentAccountId} onClick={()=>void action(()=>hrApi.preparePayrollPayment(c.id,Number(paymentAccountId)),"تم إعداد مستندات الصرف؛ راجع طلبات الموافقة المالية قبل تأكيد الصرف.")}>إعداد الصرف</button>}
          {c.status==="payment_pending"&&<><button type="button" className="primary-button" disabled={busy} onClick={()=>void action(()=>hrApi.completePayrollPayment(c.id),"تم صرف المرتبات وتحديث أقساط السلف.")}>تأكيد الصرف</button><button type="button" className="subtle-button" disabled={busy} onClick={()=>{if(window.confirm("سيتم إلغاء مستندات الصرف المسودة وإعادة دورة المرتبات إلى حالة مرحلة. هل تريد المتابعة؟")) void action(()=>hrApi.cancelPayrollPaymentPreparation(c.id),"تم إلغاء إعداد الصرف بأمان؛ لم يتم المساس بقيد استحقاق المرتبات.");}}>إلغاء إعداد الصرف</button></>}
          <button type="button" className="subtle-button" disabled={busy} onClick={()=>void showResults(c.id)}>النتائج</button>
        </td></tr>)}
      </tbody></table>{!cycles.length&&<div className="table-empty">لا توجد دورات مرتبات بعد.</div>}</div>

      <section className="report-drilldown" style={{marginTop:24}}>
        <div className="section-heading"><div><h2>إجمالي مرتبات الموظفين خلال فترة</h2><p>يعرض الدورات المرحلة أو التي تم إعداد صرفها أو صرفها فعليًا، مع الاحتفاظ بتفاصيل كل عنصر كما كان وقت الاحتساب</p></div>
          <button type="button" className="subtle-button" disabled={!payReport} onClick={exportEmployeePayReport}>تصدير CSV (Excel)</button>
        </div>
        <div className="asset-report-filters">
          <label>من تاريخ<input type="date" value={payReportFrom} onChange={e=>setPayReportFrom(e.target.value)}/></label>
          <label>إلى تاريخ<input type="date" value={payReportTo} onChange={e=>setPayReportTo(e.target.value)}/></label>
          <button type="button" className="primary-button" disabled={busy||!companyId||payReportFrom>payReportTo} onClick={()=>void loadEmployeePayReport()}>{busy?"جارٍ التحميل…":"عرض إجمالي المرتبات"}</button>
        </div>
        {payReport && <>
          <p className="asset-report-note">{payReport.currency_note}</p>
          {payReport.totals && <div className="metrics-grid report-metrics">
            <article className="metric-card"><div className="metric-top">الاستحقاقات</div><strong className="metric-value">{money(payReport.totals.earnings)}</strong></article>
            <article className="metric-card"><div className="metric-top">الاستقطاعات</div><strong className="metric-value">{money(payReport.totals.employee_deductions)}</strong></article>
            <article className="metric-card"><div className="metric-top">صافي المرتبات</div><strong className="metric-value">{money(payReport.totals.net_pay)}</strong></article>
            <article className="metric-card"><div className="metric-top">تكلفة الشركة</div><strong className="metric-value">{money(payReport.totals.company_cost)}</strong></article>
          </div>}
          <div className="data-table-wrap"><table><thead><tr><th>الموظف</th><th>الفرع</th><th>القسم</th><th>العملة</th><th>الدورات</th>{reportColumns.map(col=><th key={col.code+col.kind}>{col.name}</th>)}<th>الاستحقاقات</th><th>الاستقطاعات</th><th>حصة الشركة</th><th>الصافي</th><th>تكلفة الشركة</th><th>الفترات</th></tr></thead><tbody>
            {payReport.employees.map(employee=><tr key={employee.employee_id}><td>{employee.employee_code} — {employee.employee_name}</td><td>{employee.branch}</td><td>{employee.department||"—"}</td><td>{employee.currency}</td><td>{employee.cycle_count}</td>
              {reportColumns.map(col=><td key={col.code+col.kind}>{money(employee.components.filter(item=>item.code===col.code&&item.kind===col.kind).reduce((sum,item)=>sum+Number(item.amount),0))}</td>)}
              <td>{money(employee.earnings)}</td><td>{money(employee.employee_deductions)}</td><td>{money(employee.employer_share)}</td><td><strong>{money(employee.net_pay)}</strong></td><td>{money(employee.company_cost)}</td>
              <td><details><summary>عرض الفترات</summary><ul>{employee.periods.map(period=><li key={period.cycle_id}>{period.period_start} — {period.period_end}: {money(period.net_pay)} ({cycleLabels[period.status]||period.status})</li>)}</ul></details></td>
            </tr>)}
          </tbody></table>{!payReport.employees.length&&<div className="table-empty">لا توجد مرتبات مرحلة خلال الفترة المحددة.</div>}</div>
        </>}
      </section>

      {selectedCycle&&<><div className="section-heading" style={{marginTop:24}}><div><h2>نتائج الدورة رقم {selectedCycle}</h2><p>حصة صاحب العمل ظاهرة في جانبي الكشف كتسوية عرضية لا تؤثر على صافي الموظف</p></div></div>
        <div className="metrics-grid report-metrics"><article className="metric-card"><div className="metric-top">صافي المستحقات</div><strong className="metric-value">{money(totals.net)}</strong></article><article className="metric-card"><div className="metric-top">حصة صاحب العمل</div><strong className="metric-value">{money(totals.employer)}</strong></article><article className="metric-card"><div className="metric-top">تكلفة الشركة</div><strong className="metric-value">{money(totals.cost)}</strong></article></div>
        <div className="data-table-wrap"><table><thead><tr><th>الموظف</th>{dynamicPayrollColumns.map(column=><th key={column.code}>{column.name}</th>)}<th>الاستحقاقات الظاهرة</th><th>الاستقطاعات الظاهرة</th><th>صافي الموظف</th><th>تكلفة الشركة</th><th>تفاصيل</th></tr></thead><tbody>{results.map(r=><tr key={r.id}><td>{r.employee_code} — {r.employee_name}</td>{dynamicPayrollColumns.map(column=><td key={column.code}>{money(r.lines.filter(line=>line.code===column.code).reduce((sum,line)=>sum+Number(line.amount),0))}</td>)}<td>{money(r.displayed_earnings_total)}</td><td>{money(r.displayed_deductions_total)}</td><td><strong>{money(r.net_pay)}</strong></td><td>{money(r.company_cost)}</td><td><button type="button" className="text-action-button" onClick={()=>setSelectedPayslip(r)}>قسيمة المرتب</button></td></tr>)}</tbody></table>{!results.length&&<div className="table-empty">لا توجد نتائج لهذه الدورة.</div>}</div>

      {selectedPayslip && selectedCycle && <section className="report-drilldown payroll-slip" style={{marginTop:20}}>
        <div className="work-panel-head"><div><h3>قسيمة مرتب: {selectedPayslip.employee_name}</h3><p>كود الموظف: {selectedPayslip.employee_code} · دورة رقم {selectedCycle} · {cycles.find(c=>c.id===selectedCycle)?.period_start||""} — {cycles.find(c=>c.id===selectedCycle)?.period_end||""}</p></div>
          <div className="report-actions"><button type="button" className="subtle-button" onClick={()=>{const target=document.querySelector(".payroll-slip");if(target){target.classList.add("print-active");window.print();target.classList.remove("print-active");}}}>طباعة القسيمة / PDF</button><button type="button" className="subtle-button" onClick={()=>setSelectedPayslip(null)}>إغلاق</button></div>
        </div>
        <div className="asset-cashflow-totals"><span>الراتب الأساسي: {money(selectedPayslip.basic_salary_snapshot)}</span><span>حصة صاحب العمل: {money(selectedPayslip.employer_share_total)}</span><b>صافي المستحق: {money(selectedPayslip.net_pay)}</b></div>
        <div className="data-table-wrap"><table><thead><tr><th>البند</th><th>النوع</th><th>القيمة</th></tr></thead><tbody>
          {selectedPayslip.lines.filter(line=>line.code!=="EMPLOYER_SHARE_DISPLAY"&&line.code!=="EMPLOYER_SHARE_OFFSET").map((line,index)=><tr key={index}><td>{line.name}</td><td>{line.kind==="earning"?"استحقاق":line.kind==="deduction"?"استقطاع":line.kind==="employer_share"?"حصة صاحب العمل":"بند"}</td><td>{money(line.amount)}</td></tr>)}
        </tbody></table></div>
        <div className="asset-cashflow-totals"><span>إجمالي الاستحقاقات الظاهرة: {money(selectedPayslip.displayed_earnings_total)}</span><span>إجمالي الاستقطاعات الظاهرة: {money(selectedPayslip.displayed_deductions_total)}</span><b>صافي المرتب: {money(selectedPayslip.net_pay)}</b><span>إجمالي تكلفة الشركة: {money(selectedPayslip.company_cost)}</span></div>
        <p className="asset-report-note">تظهر حصة صاحب العمل ضمن جانبي القسيمة للشفافية، ولا تؤثر على صافي الموظف. القيم المعروضة محفوظة كلقطة تاريخية لدورة المرتبات.</p>
      </section>}

      </>}
    </>}
    {tab==="profile" && <HrEmployeeProfilePanel employees={employees} baseCurrencyId={baseCurrencyId} membershipRole={membershipRole}/>}
    {tab==="payslips" && <section className="work-panel">
      <div className="section-heading"><div><h3>مفردات راتبي</h3><p>تظهر هنا دورات المرتبات المنشورة المرتبطة بحسابك فقط.</p></div></div>
      {myPayslips.length ? myPayslips.map((slip)=><article className="report-drilldown" key={slip.id} style={{marginBottom:16}}>
        <div className="section-heading"><div><h4>{slip.period_start} — {slip.period_end}</h4><p>تاريخ الصرف المحدد: {slip.payment_date} · الحالة: {payrollStatusLabels[slip.cycle_status] || slip.cycle_status}</p></div></div>
        <div className="metrics-grid report-metrics">
          <article className="metric-card"><span>الراتب الأساسي</span><strong>{money(slip.basic_salary_snapshot)}</strong></article>
          <article className="metric-card"><span>إجمالي الاستحقاقات</span><strong>{money(slip.displayed_earnings_total)}</strong></article>
          <article className="metric-card"><span>إجمالي الاستقطاعات</span><strong>{money(slip.displayed_deductions_total)}</strong></article>
          <article className="metric-card"><span>صافي المستحق</span><strong>{money(slip.net_pay)}</strong></article>
        </div>
        <div className="table-wrap"><table><thead><tr><th>البند</th><th>النوع</th><th>القيمة</th></tr></thead><tbody>
          {slip.lines.filter(line=>!line.display_only).map((line,index)=><tr key={line.code+index}><td>{line.name}</td><td>{line.kind==="earning"?"استحقاق":line.kind==="deduction"?"استقطاع":line.kind}</td><td>{money(line.amount)}</td></tr>)}
        </tbody></table></div>
      </article>) : <div className="table-empty">لا توجد مفردات راتب منشورة لحسابك حتى الآن.</div>}
    </section>}

    {tab==="endOfService" && <HrEndOfServicePanel companyId={companyId} employees={employees} accounts={accounts} treasuryAccounts={treasuryAccounts}/>}
    {tab==="insuranceBenefits" && <HrInsuranceBenefitsPanel companyId={companyId} employees={employees}/>}
    {tab==="payrollReports" && <HrPayrollReportsPanel companyId={companyId} country={country}/>}
    {tab==="employeeLedger" && <HrEmployeeAnnualLedgerPanel companyId={companyId} employees={employees}/> }
    {tab==="bonusManagement" && <HrBonusManagementPanel companyId={companyId} employees={employees} canManage={["admin","accountant","hr_manager","payroll_officer"].includes(membershipRole||"")}/> }
    {tab==="recruitment" && <HrRecruitmentPanel companyId={companyId} baseCurrencyId={baseCurrencyId} branches={branches}/>}
    <p className="asset-report-note">ملاحظة تشغيلية: الترحيل المحاسبي والصرف يمران بمراحل اعتماد منفصلة. يجب ربط حسابات الاستقطاعات وحصة صاحب العمل، وإدخال القواعد القانونية المعتمدة قبل احتساب دورة فعلية. لا يتم تحديث أقساط السلف إلا بعد نجاح صرف مستندات الخزينة.</p>
  </section>;
}
