/*
 * دليل الحسابات: عرض الحسابات في شكل شجري، وإدارة الحسابات والأدوار المحاسبية.
 * يستقبل بيانات الشركة والنشاط والحسابات، ويبلغ الشاشة الرئيسية عند تحديث الدليل.
 */
import { useEffect, useMemo, useState, type ReactNode } from "react";
import AdmIcon from "./AdmIcon";
import { accountRoleApi, api, type Account, type AccountRole, type AccountTemplateInfo, type AccountImportPreview, type AccountImportResult, type Company } from "./api";

type Props = {
  companyId: number | null;
  companyName: string;
  activity?: string;
  activityAssignments?: NonNullable<Company["activity_assignments"]>;
  accounts: Account[];
  onRefresh: () => Promise<void>;
};

const natureNames: Record<string, string> = {
  asset: "الأصول",
  liability: "الالتزامات",
  equity: "حقوق الملكية",
  revenue: "الإيرادات",
  expense: "التكاليف والمصروفات",
};

const roleNames: Record<string, string> = {
  cash: "النقدية",
  bank: "البنوك",
  accounts_receivable: "العملاء",
  accounts_payable: "الموردون",
  inventory: "المخزون",
  sales: "إيرادات النشاط",
  sales_returns: "مردودات المبيعات",
  cogs: "تكلفة النشاط",
  operating_expense: "المصروفات التشغيلية",
  vat_input: "ضريبة المدخلات",
  vat_output: "ضريبة المخرجات",
  vat_payable: "ضريبة مستحقة",
  employee_insurance_payable: "تأمينات الموظفين",
  employer_insurance_payable: "تأمينات الشركة",
  employer_insurance_expense: "مصروف تأمينات الشركة",
  retained_earnings: "الأرباح المرحلة",
  payroll_expense: "مصروف المرتبات",
  payroll_payable: "مرتبات مستحقة",
  goods_received_not_invoiced: "استلامات غير مفوترة",
  inventory_adjustment_gain: "أرباح تسوية المخزون",
  inventory_adjustment_loss: "خسائر تسوية المخزون",
  inter_branch_clearing: "تسويات الفروع",
};

const roleNatures: Record<string, string> = {
  cash:"asset", bank:"asset", accounts_receivable:"asset", inventory:"asset", vat_input:"asset",
  accounts_payable:"liability", vat_output:"liability", vat_payable:"liability",
  employee_insurance_payable:"liability", employer_insurance_payable:"liability",
  payroll_payable:"liability", goods_received_not_invoiced:"liability", inter_branch_clearing:"liability",
  sales:"revenue", sales_returns:"revenue", inventory_adjustment_gain:"revenue",
  cogs:"expense", operating_expense:"expense", payroll_expense:"expense",
  employer_insurance_expense:"expense", inventory_adjustment_loss:"expense",
  retained_earnings:"equity",
};

const natureFilters = [
  { value: "all", label: "كل الحسابات" },
  { value: "asset", label: "الأصول" },
  { value: "liability", label: "الالتزامات" },
  { value: "equity", label: "حقوق الملكية" },
  { value: "revenue", label: "الإيرادات" },
  { value: "expense", label: "التكاليف والمصروفات" },
];

// شاشة دليل الحسابات: بناء العرض الشجري وإدارة الحسابات وربط الأدوار والاستيراد.
export default function AccountsPanel({ companyId, companyName, activity, activityAssignments, accounts, onRefresh }: Props) {
  const [roles, setRoles] = useState<AccountRole[]>([]);
  const [template, setTemplate] = useState<AccountTemplateInfo | null>(null);
  const [search, setSearch] = useState("");
  const [nature, setNature] = useState("all");
  const [showInactive, setShowInactive] = useState(false);
  const [accountKind, setAccountKind] = useState("all");
  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importPreview, setImportPreview] = useState<AccountImportPreview | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [roleSelections, setRoleSelections] = useState<Record<string, number>>({});
  const [selectedActivityId, setSelectedActivityId] = useState("");
  const [savingRole, setSavingRole] = useState<string | null>(null);

  // تحميل بيانات القوالب والأدوار اللازمة لإعداد دليل الحسابات.
const loadMeta = async () => {
    if (!companyId) { setRoles([]); setTemplate(null); return; }
    const [roleRows, templateInfo] = await Promise.all([
      accountRoleApi.list(companyId),
      api.accountTemplateInfo(companyId),
    ]);
    setRoles(roleRows);
    setTemplate(templateInfo);
  };

  useEffect(() => {
    let alive = true;
    if (!companyId) { setRoles([]); setTemplate(null); setExpanded(new Set()); return; }
    setError("");
    setRoleSelections({});
    Promise.all([accountRoleApi.list(companyId), api.accountTemplateInfo(companyId)])
      .then(([roleRows, templateInfo]) => {
        if (alive) { setRoles(roleRows); setTemplate(templateInfo); }
      })
      .catch(reason => { if (alive) setError(reason instanceof Error ? reason.message : "تعذر تحميل إعدادات دليل الحسابات."); });
    return () => { alive = false; };
  }, [companyId]);

  useEffect(() => {
    const preferred = activityAssignments?.find((item) => item.is_active && item.activity === activity)
      || activityAssignments?.find((item) => item.is_active);
    setSelectedActivityId(preferred ? String(preferred.id) : "");
    setRoleSelections({});
  }, [companyId, activity, activityAssignments]);

  useEffect(() => {
    setExpanded(new Set(accounts.filter(item => item.is_group && !item.parent).map(item => item.id)));
  }, [accounts]);

  const rolesByAccount = useMemo(() => {
    const result = new Map<number, AccountRole[]>();
    roles.forEach(role => result.set(role.account, [...(result.get(role.account) || []), role]));
    return result;
  }, [roles]);

  const visibleIds = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    const visible = new Set<number>();
    const byId = new Map(accounts.map(item => [item.id, item]));
    accounts.forEach(item => {
      const isVisible = (showInactive || item.is_active) &&
        (nature === "all" || item.nature === nature) &&
        (accountKind === "all" || (accountKind === "group" ? item.is_group : !item.is_group)) &&
        (!query || item.code.toLocaleLowerCase().includes(query) || item.name_ar.toLocaleLowerCase().includes(query));
      if (!isVisible) return;
      visible.add(item.id);
      let parent = item.parent ? byId.get(item.parent) : undefined;
      while (parent) {
        visible.add(parent.id);
        parent = parent.parent ? byId.get(parent.parent) : undefined;
      }
    });
    return visible;
  }, [accountKind, accounts, nature, search, showInactive]);

  const autoExpanded = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    const hasFilter = Boolean(query) || nature !== "all" || accountKind !== "all" || showInactive;
    const expandedIds = new Set<number>();
    if (!hasFilter) return expandedIds;
    const byId = new Map(accounts.map(item => [item.id, item]));
    accounts.forEach(item => {
      const matches = (showInactive || item.is_active) &&
        (nature === "all" || item.nature === nature) &&
        (accountKind === "all" || (accountKind === "group" ? item.is_group : !item.is_group)) &&
        (!query || item.code.toLocaleLowerCase().includes(query) || item.name_ar.toLocaleLowerCase().includes(query));
      if (!matches) return;
      let parent = item.parent ? byId.get(item.parent) : undefined;
      while (parent) {
        if (parent.is_group) expandedIds.add(parent.id);
        parent = parent.parent ? byId.get(parent.parent) : undefined;
      }
    });
    return expandedIds;
  }, [accountKind, accounts, nature, search, showInactive]);

  const matchingCount = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return accounts.filter(item => (showInactive || item.is_active) &&
      (nature === "all" || item.nature === nature) &&
      (accountKind === "all" || (accountKind === "group" ? item.is_group : !item.is_group)) &&
      (!query || item.code.toLocaleLowerCase().includes(query) || item.name_ar.toLocaleLowerCase().includes(query))).length;
  }, [accountKind, accounts, nature, search, showInactive]);

  const childrenByParent = useMemo(() => {
    const result = new Map<number | null, Account[]>();
    accounts.forEach(item => result.set(item.parent, [...(result.get(item.parent) || []), item]));
    result.forEach(items => items.sort((a, b) => a.code.localeCompare(b.code, "en", { numeric: true })));
    return result;
  }, [accounts]);

  const roots = (childrenByParent.get(null) || []).filter(item => visibleIds.has(item.id));
  const groupCount = accounts.filter(item => item.is_group).length;
  const detailCount = accounts.filter(item => !item.is_group).length;
  const activeCount = accounts.filter(item => item.is_active).length;
  const selectedAccount = accounts.find(item => item.id === selectedAccountId) || null;
  const selectedParent = selectedAccount?.parent ? accounts.find(item => item.id === selectedAccount.parent) || null : null;
  const selectedChildren = selectedAccount ? accounts.filter(item => item.parent === selectedAccount.id) : [];
  const selectedRoles = selectedAccount ? rolesByAccount.get(selectedAccount.id) || [] : [];
  const selectedPath = (() => {
    if (!selectedAccount) return [];
    const path: Account[] = [];
    const seen = new Set<number>();
    let node: Account | undefined = selectedAccount;
    while (node && !seen.has(node.id)) {
      seen.add(node.id); path.unshift(node);
      node = node.parent ? accounts.find(item => item.id === node!.parent) : undefined;
    }
    return path;
  })();

  // فتح أو طي فرع من شجرة الحسابات مع الاحتفاظ بحالة بقية الفروع.
const toggle = (id: number) => setExpanded(current => {
    const next = new Set(current);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  // تطبيق قالب دليل الحسابات الملائم لنشاط الشركة عبر واجهة الخادم.
const applyTemplate = async () => {
    if (!companyId || busy) return;
    const confirmed = window.confirm(
      "سيتم إضافة الحسابات والأدوار المحاسبية الناقصة وفق نشاط الشركة. لن يتم تعديل أو حذف أي حساب أو رصيد أو ربط قائم. هل تريد المتابعة؟"
    );
    if (!confirmed) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await api.applyAccountTemplate(companyId);
      await onRefresh();
      await loadMeta();
      setNotice(
        `تم إنشاء ${result.created_accounts.length} حسابًا جديدًا، وإعادة استخدام ${result.reused_accounts.length} حساب. تمت إضافة ${result.role_assignments_created.length} ربط محاسبي.` +
        (result.role_conflicts.length ? ` مع الحفاظ على ${result.role_conflicts.length} ربط موجود دون تغييره.` : "")
      );
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تطبيق قالب دليل الحسابات.");
    } finally { setBusy(false); }
  };


  // حفظ ربط الدور المحاسبي بالحساب المحدد لاستخدامه في الترحيل والتقارير.
const saveRoleMapping = async (role: string) => {
    if (!companyId || savingRole) return;
    const selectionKey = `${selectedActivityId || "company"}:${role}`;
    const accountId = roleSelections[selectionKey];
    const account = accounts.find(item => item.id === accountId);
    if (!account || account.is_group || !account.allow_posting || !account.is_active) {
      setError("اختر حسابًا تفصيليًا نشطًا وقابلًا للترحيل."); return;
    }
    const activityId = selectedActivityId ? Number(selectedActivityId) : null;
    const current = roles.find(item => item.role === role && item.activity === activityId);
    setSavingRole(role); setError(""); setNotice("");
    try {
      if (current) await accountRoleApi.update(current.id, { account: accountId, activity: activityId });
      else await accountRoleApi.create({ company: companyId, role, account: accountId, activity: activityId });
      await loadMeta();
      setNotice(`تم حفظ ربط «${roleNames[role] || role}» بالحساب ${account.code} - ${account.name_ar}.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر حفظ ربط الحساب.");
    } finally { setSavingRole(null); }
  };

  // معاينة ملف استيراد دليل الحسابات والتحقق من البيانات قبل اعتمادها.
const previewWorkbook = async () => {
    if (!companyId || !importFile || importBusy) return;
    setImportBusy(true); setError(""); setNotice(""); setImportPreview(null);
    try {
      const result = await api.importAccountWorkbook(companyId, importFile, "preview") as AccountImportPreview;
      setImportPreview(result);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذرت معاينة ملف Excel.");
    } finally { setImportBusy(false); }
  };

  // اعتماد بيانات الاستيراد بعد مراجعة المعاينة ونتائج التحقق.
const commitWorkbook = async () => {
    if (!companyId || !importFile || !importPreview || importPreview.errors.length || importBusy) return;
    if (!window.confirm("سيتم إضافة الحسابات الجديدة فقط. الحسابات المطابقة سيتم تخطيها، ولن يتم تعديل أو حذف أي حساب موجود. هل تعتمد الاستيراد؟")) return;
    setImportBusy(true); setError(""); setNotice("");
    try {
      const result = await api.importAccountWorkbook(companyId, importFile, "import") as AccountImportResult;
      await onRefresh();
      setImportPreview(null); setImportFile(null);
      setNotice(`تم استيراد ${result.created_accounts.length} حسابًا جديدًا وتخطي ${result.skipped_existing} حساب مطابق. لم يتم تعديل الحسابات الموجودة.`);
    } catch (reason) {
      const details = (reason as Error & {data?: {errors?: string[]}}).data?.errors || [];
      setError([reason instanceof Error ? reason.message : "تعذر اعتماد الاستيراد.", ...details].join(" · "));
    } finally { setImportBusy(false); }
  };

  // رسم عقدة الحساب وأبنائها مع مراعاة مستوى التداخل وحالة التوسيع.
const renderNode = (item: Account, depth = 0, ancestors: ReadonlySet<number> = new Set()): ReactNode => {
    if (!visibleIds.has(item.id) || ancestors.has(item.id) || depth > accounts.length) return null;
    const nextAncestors = new Set(ancestors);
    nextAncestors.add(item.id);
    const children = (childrenByParent.get(item.id) || []).filter(child => visibleIds.has(child.id));
    const hasChildren = children.length > 0;
    const isExpanded = expanded.has(item.id) || autoExpanded.has(item.id);
    const mappedRoles = rolesByAccount.get(item.id) || [];
    return <li className={`account-tree-node ${item.is_group ? "is-group" : "is-detail"} ${item.is_active ? "" : "is-inactive"} ${selectedAccountId === item.id ? "is-selected" : ""}`} key={item.id}>
      <div className="account-tree-row" style={{ paddingInlineStart: `${depth * 18 + 10}px` }}>
        <button type="button" className={`account-tree-toggle ${item.is_group ? "group-toggle" : "leaf-toggle"}`}
          onClick={() => hasChildren && toggle(item.id)} disabled={!hasChildren} aria-label={hasChildren ? (isExpanded ? "طي المجموعة" : "توسيع المجموعة") : "حساب تفصيلي"}>
          {hasChildren ? (isExpanded ? "⌄" : "‹") : "·"}
        </button>
        <span className={`account-tree-kind ${item.is_group ? "group-kind" : "detail-kind"}`}>{item.is_group ? "▦" : "◦"}</span>
        <span className="account-tree-code" dir="ltr">{item.code}</span>
        <span className="account-tree-name">{item.name_ar}</span>
        <button type="button" className="subtle-button account-tree-details-button" onClick={() => setSelectedAccountId(item.id)} aria-label={`عرض تفاصيل الحساب ${item.code}`}>التفاصيل</button>
        <span className="account-role-chips">{mappedRoles.map(role => <span className="account-role-chip" key={role.id}>{roleNames[role.role] || role.role}{role.activity_code ? ` · ${{commercial:"تجاري",service:"خدمي",medical:"طبي",restaurants:"مطاعم",industrial:"صناعي"}[role.activity_code] || role.activity_code}` : " · عام"}</span>)}</span>
        <span className={`account-tree-type ${item.is_group ? "group-type" : "detail-type"}`}>{item.is_group ? "مجموعة" : "تفصيلي"}</span>
        <span className={`account-tree-status ${item.is_active ? "active" : "inactive"}`}>{item.is_active ? "نشط" : "موقوف"}</span>
      </div>
      {hasChildren && isExpanded && <ul className="account-tree-children">{children.map(child => renderNode(child, depth + 1, nextAncestors))}</ul>}
    </li>;
  };

  return <section className="work-panel accounts-premium-panel">
    <div className="accounts-hero">
      <div className="accounts-hero-copy">
        <span className="accounts-eyebrow">FINANCIAL STRUCTURE · ADMRAIL ERP V2</span>
        <h2>دليل الحسابات</h2>
        <p>شجرة مالية موحدة، مرنة حسب النشاط، وأرقام حسابات مستقلة عن منطق الترحيل المحاسبي.</p>
        <div className="accounts-company-line"><strong>{companyName || "الشركة"}</strong>{template?.activity_label && <span>{template.activity_label}</span>}</div>
      </div>
      <div className="accounts-hero-mark" aria-hidden="true"><span>∑</span><i>◇</i></div>
    </div>

    <div className="accounts-stat-grid">
      <article><span>إجمالي الحسابات</span><strong>{accounts.length.toLocaleString("ar-EG")}</strong><small>الحسابات المسجلة بالشركة</small></article>
      <article><span>الحسابات التجميعية</span><strong>{groupCount.toLocaleString("ar-EG")}</strong><small>مستويات تنظيم الشجرة</small></article>
      <article><span>الحسابات التفصيلية</span><strong>{detailCount.toLocaleString("ar-EG")}</strong><small>الحسابات القابلة للترحيل</small></article>
      <article><span>الحسابات النشطة</span><strong>{activeCount.toLocaleString("ar-EG")}</strong><small>دون الحسابات الموقوفة</small></article>
    </div>

    <div className="account-template-card">
      <div className="template-icon">✧</div>
      <div className="template-copy">
        <strong>قالب دليل الحسابات حسب النشاط</strong>
        <p>{template ? `القالب المتاح: ${template.activity_label} · ${template.template_account_count} حسابًا منظمًا.` : "يتم تحميل بيانات قالب النشاط…"}</p>
        <small>الأصول والالتزامات والضرائب والتأمينات لها نطاقات مستقلة. ويمكن تخصيص الأرقام دون تغيير أدوار الحسابات أو القيود.</small>
      </div>
      <button type="button" className="primary-button template-apply-button" onClick={() => void applyTemplate()} disabled={!companyId || busy || !template}>
        {busy ? "جارٍ التجهيز…" : <><AdmIcon name="check" size={16} /> {accounts.length ? "استكمال الحسابات الناقصة" : "تجهيز دليل الحسابات"}</>}
      </button>
    </div>

    {error && <div className="error-banner">{error}</div>}
    {notice && <div className="success-banner">{notice}</div>}

    <div className="account-import-card">
      <div className="account-import-heading"><div><strong>استيراد شجرة من Excel</strong><p>ارفع ملف .xlsx لمعاينته وفحص الأكواد والحسابات الأب قبل أي حفظ.</p></div><span>معاينة آمنة</span></div>
      <div className="account-import-controls">
        <a className="subtle-button" href="/api/accounting/account-import/" download>تحميل نموذج Excel</a>
        <input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={event => { setImportFile(event.target.files?.[0] || null); setImportPreview(null); }} aria-label="اختيار ملف شجرة الحسابات Excel" />
        <button type="button" className="subtle-button" disabled={!importFile || importBusy} onClick={() => void previewWorkbook()}>{importBusy ? "جارٍ الفحص…" : <><AdmIcon name="check" size={16} /> معاينة وفحص الملف</>}</button>
        {importPreview && <button type="button" className="primary-button" disabled={importBusy || importPreview.errors.length > 0 || importPreview.summary.blocked > 0} onClick={() => void commitWorkbook()}>{importBusy ? "جارٍ الاعتماد…" : <><AdmIcon name="save" size={16} /> اعتماد الاستيراد</>}</button>}
      </div>
      <small>الأعمدة المطلوبة: كود الحساب، اسم الحساب، طبيعة الحساب، التصنيف (مجموعة/تفصيلي). كود الأب اختياري للحسابات الرئيسية.</small>
      {importPreview && <div className="account-import-preview">
        <div className="account-import-summary"><span>إجمالي الصفوف: <b>{importPreview.summary.total}</b></span><span>جديد: <b>{importPreview.summary.ready_to_create}</b></span><span>مطابق موجود: <b>{importPreview.summary.already_exists}</b></span><span>يحتاج مراجعة: <b>{importPreview.summary.blocked}</b></span><span>تحذيرات أسماء: <b>{importPreview.summary.warnings}</b></span></div>
        {importPreview.errors.length > 0 && <div className="error-banner">{importPreview.errors.slice(0, 12).map((item, index) => <div key={index}>{item}</div>)}{importPreview.errors.length > 12 && <div>… و{importPreview.errors.length - 12} ملاحظة أخرى</div>}</div>}
        <div className="data-table-wrap"><table><thead><tr><th>صف Excel</th><th>الكود</th><th>اسم الحساب</th><th>الأب</th><th>الحالة</th></tr></thead><tbody>{importPreview.rows.slice(0, 30).map(row => <tr key={row.excel_row}><td>{row.excel_row}</td><td dir="ltr">{row.code}</td><td>{row.name_ar}</td><td dir="ltr">{row.parent_code || "—"}</td><td>{row.errors.length ? row.errors.join(" ") : row.status}{row.warnings?.length ? <small className="import-row-warning"> · {row.warnings.join(" ")}</small> : null}</td></tr>)}</tbody></table></div>
        {importPreview.rows.length > 30 && <small>تم عرض أول 30 صفًا من أصل {importPreview.rows.length}.</small>}
        {importPreview.errors.length === 0 && <div className="success-banner">الفحص سليم. لم يتم حفظ أي بيانات بعد؛ اضغط اعتماد الاستيراد لإضافة الحسابات الجديدة.</div>}
      </div>}
    </div>

    <section className="account-role-manager">
      <div className="account-role-manager-heading">
        <div><h3>إدارة ربط الأدوار المحاسبية</h3><p>اختَر الحساب الفعلي لكل وظيفة محاسبية. تغيير الربط لا يغيّر أكواد الحسابات أو القيود السابقة.</p></div>
        <span>{roles.filter(item => item.activity === (selectedActivityId ? Number(selectedActivityId) : null)).length} / {Object.keys(roleNames).length} مربوط لهذا النطاق</span>
      </div>
      <label className="account-role-activity-filter">النشاط المحاسبي
        <select value={selectedActivityId} onChange={event => setSelectedActivityId(event.target.value)}>
          <option value="">ربط عام للشركة (افتراضي)</option>
          {(activityAssignments || []).filter(item => item.is_active).map(item => <option key={item.id} value={item.id}>{{commercial:"تجاري",service:"خدمي",medical:"طبي",restaurants:"مطاعم",industrial:"صناعي"}[item.activity]}</option>)}
        </select>
      </label>
      <div className="account-role-manager-grid">
        {Object.entries(roleNames).map(([role, label]) => {
          const activityId = selectedActivityId ? Number(selectedActivityId) : null;
          const current = roles.find(item => item.role === role && item.activity === activityId);
          const inherited = activityId !== null ? roles.find(item => item.role === role && item.activity === null) : undefined;
          const selectionKey = `${selectedActivityId || "company"}:${role}`;
          const selected = roleSelections[selectionKey] ?? current?.account ?? inherited?.account ?? 0;
          const eligible = accounts.filter(item => item.is_active && !item.is_group && item.allow_posting && (!roleNatures[role] || item.nature === roleNatures[role]));
          const selectedAccount = accounts.find(item => item.id === selected);
          const changed = Boolean(selected && selected !== current?.account);
          return <div className="account-role-manager-row" key={role}>
            <div className="account-role-manager-label"><strong>{label}</strong><small>{current ? `مرتبط حاليًا: ${current.account_code}` : inherited ? `افتراضي الشركة: ${inherited.account_code}` : "غير مربوط بعد"}</small></div>
            <select value={selected || ""} onChange={event => setRoleSelections(previous => ({...previous, [selectionKey]: Number(event.target.value)}))}>
              <option value="">اختر حسابًا تفصيليًا</option>
              {eligible.map(account => <option key={account.id} value={account.id}>{account.code} — {account.name_ar}</option>)}
            </select>
            <button type="button" className="subtle-button" disabled={!selected || !changed || savingRole !== null || !selectedAccount} onClick={() => void saveRoleMapping(role)}>
              {savingRole === role ? "جارٍ الحفظ…" : current ? <><AdmIcon name="edit" size={16} /> تغيير الربط</> : "ربط الحساب"}
            </button>
          </div>;
        })}
      </div>
      <small className="account-role-manager-footnote">لا يمكن ربط حساب من شركة أخرى أو حساب تجميعي أو موقوف. يمكن ربط الدور مرة واحدة لكل نشاط، مع الاحتفاظ بربط عام احتياطي للشركة.</small>
    </section>

    <div className="account-tree-toolbar">
      <div className="account-tree-toolbar-title"><div><h3>الشجرة المحاسبية</h3><p>ابدأ بالمجموعات الرئيسية، وافتح السهم للوصول للمستويات الداخلية ثم الحساب التفصيلي.</p></div><span>{matchingCount.toLocaleString("ar-EG")} نتيجة</span></div>
      <div className="account-tree-controls">
        <label className="account-tree-search"><span>⌕</span><input value={search} onChange={event => setSearch(event.target.value)} placeholder="ابحث برقم الحساب أو اسمه…" /></label>
        <select value={nature} onChange={event => setNature(event.target.value)} aria-label="تصفية حسب طبيعة الحساب">
          {natureFilters.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
        </select>
        <select value={accountKind} onChange={event => setAccountKind(event.target.value)} aria-label="تصفية حسب تصنيف الحساب">
          <option value="all">مجموعات وتفصيلي</option><option value="group">الحسابات التجميعية</option><option value="detail">الحسابات التفصيلية</option>
        </select>
        <label className="account-tree-inactive"><input type="checkbox" checked={showInactive} onChange={event => setShowInactive(event.target.checked)} /> إظهار الموقوف</label>
        <button type="button" className="subtle-button" onClick={() => setExpanded(new Set(accounts.filter(item => item.is_group).map(item => item.id)))}><AdmIcon name="add" size={16} /> فتح الكل</button>
        <button type="button" className="subtle-button" onClick={() => setExpanded(new Set(accounts.filter(item => item.is_group && !item.parent).map(item => item.id)))}><AdmIcon name="close" size={16} /> عرض المستويات الرئيسية</button>
        {(search || nature !== "all" || accountKind !== "all" || showInactive) && <button type="button" className="subtle-button" onClick={() => { setSearch(""); setNature("all"); setAccountKind("all"); setShowInactive(false); }}><AdmIcon name="close" size={16} /> مسح البحث والفلاتر</button>}
      </div>
    </div>

    <div className="account-tree-legend"><span><i className="nature-dot asset"></i>المجموعة: عنوان يجمع الحسابات ولا تُرحّل عليه قيود</span><span><i className="nature-dot equity"></i>التفصيلي: الحساب الذي تُسجل عليه القيود</span></div>

    <div className="account-tree-legend">
      {Object.entries(natureNames).map(([key, label]) => <span key={key}><i className={`nature-dot ${key}`}></i>{label}</span>)}
    </div>

    <div className="account-tree-shell">
      <div className="account-tree-columns" aria-hidden="true"><span></span><span></span><span>كود الحساب</span><span>اسم الحساب</span><span>التفاصيل</span><span>الدور المحاسبي</span><span>التصنيف</span><span>الحالة</span></div>
      {roots.length ? <ul className="account-tree-root">{roots.map(item => renderNode(item))}</ul> :
        <div className="account-tree-empty"><span>⌕</span><strong>{accounts.length ? "لا توجد نتائج مطابقة" : "دليل الحسابات لم يُجهز بعد"}</strong><p>{accounts.length ? "غيّر كلمات البحث أو الفلتر المختار." : "استخدم قالب النشاط بالأعلى لإنشاء الهيكل المحاسبي الأولي."}</p></div>}
    </div>

    {selectedAccount && <section className="account-selected-details" aria-live="polite">
      <div className="account-selected-details-heading"><div><h3>بطاقة الحساب</h3><p>بيانات تعريفية وتنظيمية للحساب المحدد، دون تغيير أي حركة أو رصيد.</p></div><button type="button" className="subtle-button" onClick={() => setSelectedAccountId(null)}>إغلاق التفاصيل</button></div>
      <div className="account-selected-identity"><strong dir="ltr">{selectedAccount.code}</strong><span>{selectedAccount.name_ar}</span><small>{natureNames[selectedAccount.nature] || selectedAccount.nature}</small></div>
      <div className="account-selected-grid">
        <div><small>الحساب الأب</small><strong>{selectedParent ? `${selectedParent.code} — ${selectedParent.name_ar}` : "حساب رئيسي"}</strong></div>
        <div><small>نوع الحساب</small><strong>{selectedAccount.is_group ? "تجميعي" : "تفصيلي"}</strong></div>
        <div><small>السماح بالترحيل</small><strong>{selectedAccount.allow_posting ? "مسموح" : "غير مسموح"}</strong></div>
        <div><small>الحالة</small><strong>{selectedAccount.is_active ? "نشط" : "موقوف"}</strong></div>
        <div><small>عدد الحسابات التابعة مباشرة</small><strong>{selectedChildren.length.toLocaleString("ar-EG")}</strong></div>
        <div><small>الأدوار المحاسبية المرتبطة</small><strong>{selectedRoles.length.toLocaleString("ar-EG")}</strong></div>
      </div>
      <div className="account-selected-path"><small>المسار داخل الشجرة</small><div>{selectedPath.map((node,index)=><span key={node.id}>{index > 0 ? " ← " : ""}{node.code} — {node.name_ar}</span>)}</div></div>
      {selectedRoles.length > 0 && <div className="account-selected-roles"><small>وظائف الحساب في النظام</small><div>{selectedRoles.map(role=><span className="account-role-chip" key={role.id}>{roleNames[role.role] || role.role}{role.activity_code ? ` · ${role.activity_code}` : " · عام"}</span>)}</div></div>}
    </section>}

    <div className="account-roles-footer">
      <div><strong>أدوار الحسابات المحاسبية</strong><p>الأنظمة والتقارير تعتمد على الدور، وليس على رقم الحساب.</p></div>
      <span>{roles.length.toLocaleString("ar-EG")} ربطًا</span>
    </div>
    {roles.length > 0 && <div className="account-role-grid">{roles.map(role => <div className="account-role-item" key={role.id}>
      <span>{roleNames[role.role] || role.role}</span><strong dir="ltr">{role.account_code}</strong>
    </div>)}</div>}
  </section>;
}
