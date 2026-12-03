/*
 * صلاحيات مستخدمي الشركة: إدارة العضويات والأدوار ونطاق الفروع المسموح بها.
 * تعتمد العمليات المتاحة على صلاحية المستخدم التي يرجعها الخادم.
 */
import { useEffect, useState, type FormEvent } from "react";
import AdmIcon from "./AdmIcon";
import { api, type Branch, type CompanyMembership, type CompanyUserLookup } from "./api";

type Props = { companyId: number | null };
const permissionModules = [
  ["accounting", "المحاسبة"], ["sales", "المبيعات"], ["purchasing", "المشتريات"],
  ["inventory", "المخزون"], ["treasury", "الخزينة والبنوك"], ["fixed_assets", "الأصول الثابتة"],
  ["customers", "العملاء"], ["suppliers", "الموردون"], ["hr", "الموارد البشرية"], ["reports", "التقارير"],
  ["tax", "الضرائب والإقرارات"], ["approvals", "الموافقات"], ["setup", "إعدادات الشركة"],
] as const;
const permissionActions = [
  ["view", "العرض"], ["create", "الإضافة"], ["update", "التعديل"], ["delete", "الحذف"],
  ["post", "الترحيل / التنفيذ"], ["approve", "الاعتماد"], ["export", "التصدير"],
] as const;
const permissionScreens = [
  ["journals", "قيود اليومية"], ["accounts", "دليل الحسابات"], ["cost-centers", "مراكز التكلفة"],
  ["fiscal-years", "السنوات المالية والإقفال"], ["accruals", "التسويات الدورية"],
  ["trial-balance", "ميزان المراجعة"], ["balance-sheet", "قائمة المركز المالي"], ["income-statement", "قائمة الدخل"],
  ["general-ledger", "دفتر الأستاذ العام"], ["equity-changes", "التغيرات في حقوق الملكية"],
  ["cash-flow-activity", "تحليل الحركات النقدية"], ["cash-flow-direct", "التدفقات النقدية — الطريقة المباشرة"],
  ["cash-flow-indirect", "التدفقات النقدية — الطريقة غير المباشرة"], ["expense-analysis", "تحليل المصروفات"],
  ["party-statements", "كشوف حسابات العملاء والموردين"], ["operational-reconciliation", "المطابقة التشغيلية"],
  ["tax", "الضرائب والإقرارات"], ["customers", "العملاء"], ["sales-workflow", "دورة المبيعات"],
  ["suppliers", "الموردون"], ["purchasing", "دورة المشتريات"], ["inventory", "المخزون والمستودعات"],
  ["treasury", "الخزينة والبنوك"], ["fixed-assets", "الأصول الثابتة"], ["hr", "الموارد البشرية"],
  ["approvals", "الموافقات"], ["access", "المستخدمون والصلاحيات"], ["setup", "إعدادات الشركة"],
] as const;
const roleNames: Record<CompanyMembership["role"], string> = {
  admin: "مدير الشركة", accountant: "محاسب", viewer: "مشاهد", warehouse_clerk: "أمين مخزن",
  hr_manager: "مدير الموارد البشرية", hr_officer: "شؤون العاملين", payroll_officer: "مسؤول الرواتب",
  attendance_officer: "مسؤول الحضور والانصراف", hr_auditor: "مراجع الموارد البشرية", internal_auditor: "مراجع داخلي", purchasing_manager: "مدير المشتريات", purchasing_officer: "مسؤول المشتريات", sales_manager: "مدير المبيعات", sales_officer: "مسؤول المبيعات", warehouse_manager: "مدير المخازن", employee: "موظف",
};

// شاشة إدارة مستخدمي الشركة وتحديد الأدوار ونطاق الفروع المسموح بها.
export default function CompanyAccessPanel({ companyId }: Props) {
  const [rows, setRows] = useState<CompanyMembership[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [canManage, setCanManage] = useState(false);
  const [search, setSearch] = useState("");
  const [users, setUsers] = useState<CompanyUserLookup[]>([]);
  const [selectedUser, setSelectedUser] = useState("");
  const [role, setRole] = useState<CompanyMembership["role"]>("accountant");
  const [allBranches, setAllBranches] = useState(true);
  const [selectedBranches, setSelectedBranches] = useState<number[]>([]);
  const [editing, setEditing] = useState<number | null>(null);
  const [editRole, setEditRole] = useState<CompanyMembership["role"]>("viewer");
  const [editActive, setEditActive] = useState(true);
  const [editAllBranches, setEditAllBranches] = useState(false);
  const [editBranches, setEditBranches] = useState<number[]>([]);
  const [editModuleDenials, setEditModuleDenials] = useState<Record<string, string[]>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // تحميل عضويات الشركة والفروع وصلاحية إدارة المستخدمين.
const refresh = async () => {
    if (!companyId) return;
    setBusy(true); setError("");
    try {
      const [membership, list, branchList] = await Promise.all([
        api.currentMembership(companyId), api.memberships(companyId), api.branches(companyId),
      ]);
      setCanManage(membership.role === "admin");
      setRows(list); setBranches(branchList);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحميل المستخدمين والصلاحيات.");
    } finally { setBusy(false); }
  };
  useEffect(() => {
    setRows([]); setUsers([]); setEditing(null); setError(""); setNotice("");
    void refresh();
  }, [companyId]);

  // البحث عن حسابات المستخدمين لإضافتها إلى عضوية الشركة.
const findUsers = async (event: FormEvent) => {
    event.preventDefault();
    if (!companyId || search.trim().length < 2) return;
    setBusy(true); setError("");
    try { setUsers(await api.searchCompanyUsers(companyId, search.trim())); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر البحث عن المستخدم."); }
    finally { setBusy(false); }
  };

  // إنشاء عضوية مستخدم جديدة بالدور والفروع المحددة.
const create = async (event: FormEvent) => {
    event.preventDefault();
    if (!companyId || !selectedUser) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api.createMembership({
        company: companyId, user: Number(selectedUser), role, all_branches: allBranches,
        branches: allBranches ? [] : selectedBranches, is_active: true,
      });
      setSelectedUser(""); setUsers([]); setSearch("");
      setNotice("تمت إضافة المستخدم بالصلاحيات المحددة.");
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذرت إضافة المستخدم."); }
    finally { setBusy(false); }
  };

  // تجهيز نموذج تعديل العضوية بالقيم الحالية للمستخدم المختار.
const beginEdit = (row: CompanyMembership) => {
    setEditing(row.id); setEditRole(row.role); setEditActive(row.is_active);
    setEditAllBranches(row.all_branches); setEditBranches(row.branches);
    setEditModuleDenials(row.module_denials || {});
  };
  // حفظ تغييرات الدور ونطاق الفروع وحالة عضوية المستخدم.
const saveEdit = async (row: CompanyMembership) => {
    setBusy(true); setError(""); setNotice("");
    try {
      await api.updateMembership(row.id, {
        role: editRole, is_active: editActive, all_branches: editAllBranches,
        branches: editAllBranches ? [] : editBranches,
        module_denials: editModuleDenials,
      });
      setEditing(null); setNotice("تم تحديث صلاحيات المستخدم.");
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحديث الصلاحيات."); }
    finally { setBusy(false); }
  };
  const toggleModuleDenial = (module: string, action: string) => {
    setEditModuleDenials(current => {
      const actions = new Set(current[module] || []);
      if (actions.has(action)) actions.delete(action); else actions.add(action);
      const next = { ...current };
      if (actions.size) next[module] = [...actions]; else delete next[module];
      return next;
    });
  };
  // إضافة فرع إلى الاختيارات أو إزالته دون تكرار المعرفات.
const toggle = (items: number[], id: number, setter: (value: number[]) => void) =>
    setter(items.includes(id) ? items.filter(x => x !== id) : [...items, id]);

  if (!companyId) return <section className="work-panel company-access-panel"><div className="table-empty">اختر الشركة لإدارة المستخدمين والصلاحيات.</div></section>;
  return <section className="work-panel">
    <div className="work-panel-head"><div><h2>إدارة المستخدمين والصلاحيات</h2><p>تحديد دور كل مستخدم ونطاق الفروع المسموح له بالوصول إليها.</p></div><span className="coming-soon">{canManage ? "مدير الشركة" : "عرض فقط"}</span></div>
    <div className="access-overview-grid" aria-label="ملخص عضويات الشركة">
      <div className="access-overview-card"><span className="access-overview-icon"><AdmIcon name="users" size={19} /></span><div className="access-overview-copy"><span>إجمالي المستخدمين</span><strong>{rows.length.toLocaleString("ar-EG")}</strong></div></div>
      <div className="access-overview-card"><span className="access-overview-icon"><AdmIcon name="approvals" size={19} /></span><div className="access-overview-copy"><span>العضويات النشطة</span><strong>{rows.filter(row => row.is_active).length.toLocaleString("ar-EG")}</strong></div></div>
      <div className="access-overview-card"><span className="access-overview-icon"><AdmIcon name="settings" size={19} /></span><div className="access-overview-copy"><span>مديرو الشركة</span><strong>{rows.filter(row => row.role === "admin").length.toLocaleString("ar-EG")}</strong></div></div>
      <div className="access-overview-card"><span className="access-overview-icon"><AdmIcon name="monitor" size={19} /></span><div className="access-overview-copy"><span>مستخدمون بنطاق فروع محدد</span><strong>{rows.filter(row => !row.all_branches).length.toLocaleString("ar-EG")}</strong></div></div>
    </div>
    {error && <div className="error-banner">{error}</div>}
    {notice && <div className="success-banner">{notice}</div>}
    {canManage && <>
      <form className="inventory-form" onSubmit={findUsers}>
        <label>البحث عن مستخدم لإضافته<input minLength={2} value={search} onChange={e => setSearch(e.target.value)} placeholder="اسم المستخدم أو الاسم الظاهر" /></label>
        <div className="inventory-form-actions"><button className="primary-button" type="submit" disabled={busy || search.trim().length < 2}><AdmIcon name="check" size={16} /> بحث</button></div>
      </form>
      {users.length > 0 && <form className="inventory-form" onSubmit={create}>
        <label>المستخدم<select required value={selectedUser} onChange={e => setSelectedUser(e.target.value)}><option value="">اختر المستخدم</option>{users.map(user => <option key={user.id} value={user.id}>{user.display_name || user.username} · @{user.username}</option>)}</select></label>
        <label>الدور<select value={role} onChange={e => setRole(e.target.value as CompanyMembership["role"])}><option value="accountant">محاسب</option><option value="viewer">مشاهد</option><option value="warehouse_clerk">أمين مخزن</option><option value="hr_manager">مدير الموارد البشرية</option><option value="hr_officer">شؤون العاملين</option><option value="payroll_officer">مسؤول الرواتب</option><option value="attendance_officer">مسؤول الحضور والانصراف</option><option value="hr_auditor">مراجع الموارد البشرية</option><option value="internal_auditor">مراجع داخلي</option><option value="purchasing_manager">مدير المشتريات</option><option value="purchasing_officer">مسؤول المشتريات</option><option value="sales_manager">مدير المبيعات</option><option value="sales_officer">مسؤول المبيعات</option><option value="warehouse_manager">مدير المخازن</option><option value="employee">موظف</option><option value="admin">مدير الشركة</option></select></label>
        <label className="inventory-wide"><span><input type="checkbox" checked={allBranches} onChange={e => setAllBranches(e.target.checked)} /> السماح بالوصول إلى جميع فروع الشركة</span></label>
        {!allBranches && <div className="inventory-wide inventory-form-row">{branches.map(branch => <label key={branch.id}><span><input type="checkbox" checked={selectedBranches.includes(branch.id)} onChange={() => toggle(selectedBranches, branch.id, setSelectedBranches)} /> {branch.code} · {branch.name_ar}</span></label>)}</div>}
        <div className="inventory-form-actions"><button className="primary-button" type="submit" disabled={busy || !selectedUser}><AdmIcon name="add" size={16} /> إضافة المستخدم</button></div>
      </form>}
    </>}
    <div className="customer-toolbar"><div className="customer-count">المستخدمون المرتبطون بالشركة <strong>{rows.length.toLocaleString("ar-EG")}</strong></div><button type="button" className="subtle-button" disabled={busy} onClick={() => void refresh()}><AdmIcon name="refresh" size={16} /> تحديث القائمة</button></div>
    <div className="data-table-wrap"><table><thead><tr><th>اسم الموظف / المستخدم</th><th>الدور</th><th>نطاق الفروع</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>
      {rows.map(row => <tr key={row.id}>
        <td><strong>{row.employee_name || row.display_name || row.username}</strong><br /><small dir="ltr">@{row.username}</small></td>
        <td>{editing === row.id ? <><select value={editRole} onChange={e => setEditRole(e.target.value as CompanyMembership["role"])}><option value="admin">مدير الشركة</option><option value="accountant">محاسب</option><option value="viewer">مشاهد</option><option value="warehouse_clerk">أمين مخزن</option><option value="hr_manager">مدير الموارد البشرية</option><option value="hr_officer">شؤون العاملين</option><option value="payroll_officer">مسؤول الرواتب</option><option value="attendance_officer">مسؤول الحضور والانصراف</option><option value="hr_auditor">مراجع الموارد البشرية</option><option value="internal_auditor">مراجع داخلي</option><option value="purchasing_manager">مدير المشتريات</option><option value="purchasing_officer">مسؤول المشتريات</option><option value="sales_manager">مدير المبيعات</option><option value="sales_officer">مسؤول المبيعات</option><option value="warehouse_manager">مدير المخازن</option><option value="employee">موظف</option></select><details className="membership-permission-denials"><summary>تخصيص الصلاحيات حسب القسم</summary><small>المنع هنا لا يمنح صلاحيات إضافية على الدور الأساسي.</small>{permissionModules.map(([module, moduleLabel]) => <details key={module}><summary>{moduleLabel}</summary><div className="access-branch-editor">{permissionActions.map(([action, actionLabel]) => <label key={action}><input type="checkbox" checked={(editModuleDenials[module] || []).includes(action)} onChange={() => toggleModuleDenial(module, action)} /> منع {actionLabel}</label>)}</div></details>)}<details><summary>تخصيص مستقل حسب الشاشة</summary><small>يمكن إخفاء شاشة بعينها أو منع إجراءات محددة داخلها، دون إخفاء بقية شاشات القسم.</small>{permissionScreens.map(([screen, screenLabel]) => <details key={screen}><summary>{screenLabel}</summary><div className="access-branch-editor">{permissionActions.map(([action, actionLabel]) => <label key={action}><input type="checkbox" checked={(editModuleDenials[`screen:${screen}`] || []).includes(action)} onChange={() => toggleModuleDenial(`screen:${screen}`, action)} /> منع {actionLabel}</label>)}</div></details>)}</details></details></> : roleNames[row.role]}</td>
        <td>{editing === row.id ? <div className="access-branch-editor"><label><input type="checkbox" checked={editAllBranches} onChange={e => setEditAllBranches(e.target.checked)} /> كل الفروع</label>{!editAllBranches && branches.map(branch => <label key={branch.id}><input type="checkbox" checked={editBranches.includes(branch.id)} onChange={() => toggle(editBranches, branch.id, setEditBranches)} /> {branch.code}</label>)}</div> : row.all_branches ? "جميع الفروع" : branches.filter(b => row.branches.includes(b.id)).map(b => b.code).join("، ") || "لا توجد فروع محددة"}</td>
        <td>{editing === row.id ? <label><input type="checkbox" checked={editActive} onChange={e => setEditActive(e.target.checked)} /> نشط</label> : row.is_active ? "نشط" : "معطل"}</td>
        <td>{canManage && (editing === row.id ? <div className="table-actions"><button type="button" className="primary-button" disabled={busy} onClick={() => void saveEdit(row)}><AdmIcon name="save" size={16} /> حفظ</button><button type="button" className="subtle-button" onClick={() => setEditing(null)}><AdmIcon name="close" size={16} /> إلغاء</button></div> : <button type="button" className="subtle-button" disabled={busy} onClick={() => beginEdit(row)}><AdmIcon name="edit" size={16} /> تعديل الصلاحيات</button>)}</td>
      </tr>)}
      {!rows.length && <tr><td colSpan={5}>لا توجد عضويات مسجلة لهذه الشركة.</td></tr>}
    </tbody></table></div>
    <p className="inventory-report-note">يمكن تخصيص منع العرض والإضافة والتعديل والحذف والترحيل والاعتماد والتصدير لكل قسم أو شاشة بجانب الدور الأساسي. عند منع العرض تختفي الشاشة المحددة من قائمة الموظف ولوحة الوحدات، ويُمنع الوصول إلى واجهاتها البرمجية المدعومة أيضًا. هذه القيود لا تمنح صلاحيات إضافية. الأدوار تشمل مدير الشركة والمحاسب وأمين المخزن، وأدوار الموارد البشرية: مدير HR، شؤون العاملين، مسؤول الرواتب، مسؤول الحضور والانصراف، مراجع HR للقراءة فقط، والموظف لبياناته وطلباته الذاتية. لا يمكن تعطيل آخر مدير نشط للشركة، ولا يمكن منح المستخدم فروعًا تتبع شركة أخرى.</p>
  </section>;
}
