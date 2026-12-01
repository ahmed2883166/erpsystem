/*
 * إدارة الموردين: البحث وعرض بيانات الموردين وإنشاءها وتعديلها.
 * تشمل بيانات التعريف والاتصال والحد الائتماني وشروط السداد.
 */
import { useEffect, useMemo, useState } from "react";
import AdmIcon from "./AdmIcon";
import { formatMoney } from "./formatters";
import CustomExcelExportButton from "./CustomExcelExportButton";
import { api, type Supplier } from "./api";

type Props = { companyId: number | null };
const money = (value: string) => formatMoney(value);

// شاشة إدارة الموردين والبحث في السجل وفتح نموذج الإضافة أو التعديل.
export default function SuppliersPanel({ companyId }: Props) {
  const [rows, setRows] = useState<Supplier[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "inactive">("all");
  const [error, setError] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState({
    code: "", supplier_type: "company" as "company" | "individual",
    name_ar: "", tax_number: "", phone: "", mobile: "", email: "",
    credit_limit: "0", payment_terms_days: "0", address: "",
  });
  const resetForm = () => {
    setEditingId(null);
    setForm({ code: "", supplier_type: "company", name_ar: "", tax_number: "", phone: "", mobile: "", email: "", credit_limit: "0", payment_terms_days: "0", address: "" });
  };

  // تحميل قائمة الموردين للشركة الحالية وتحديث نتائج العرض.
const refresh = async () => {
    if (!companyId) { setRows([]); return; }
    setLoading(true); setError("");
    try { setRows(await api.suppliers(companyId)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تحميل الموردين."); }
    finally { setLoading(false); }
  };
  useEffect(() => { void refresh(); resetForm(); setShowForm(false); }, [companyId]);

  const filtered = useMemo(() => rows.filter((supplier) =>
    [supplier.code, supplier.name_ar, supplier.name_en, supplier.tax_number, supplier.phone, supplier.mobile]
      .join(" ").toLocaleLowerCase("ar").includes(search.toLocaleLowerCase("ar"))
      && (statusFilter === "all" || (statusFilter === "active" ? supplier.is_active : !supplier.is_active))
  ), [rows, search, statusFilter]);
  const activeCount = rows.filter((supplier) => supplier.is_active).length;
  const inactiveCount = rows.length - activeCount;

  // التحقق من نموذج المورد ثم إنشاء السجل أو تحديثه عبر API.
const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!companyId) return;
    setSaving(true); setError("");
    try {
      const payload = { ...form, company: companyId, credit_limit: form.credit_limit || "0", payment_terms_days: Number(form.payment_terms_days || 0) };
      if (editingId) await api.updateSupplier(editingId, payload);
      else await api.createSupplier(payload);
      setForm({ code: "", supplier_type: "company", name_ar: "", tax_number: "", phone: "", mobile: "", email: "", credit_limit: "0", payment_terms_days: "0", address: "" });
      setShowForm(false); setEditingId(null); await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر حفظ المورد."); }
    finally { setSaving(false); }
  };

  // فتح نموذج تعديل المورد مع تحميل بياناته الحالية.
  const editSupplier = (supplier: Supplier) => {
    setEditingId(supplier.id);
    setForm({
      code: supplier.code, supplier_type: supplier.supplier_type, name_ar: supplier.name_ar,
      tax_number: supplier.tax_number || "", phone: supplier.phone || "", mobile: supplier.mobile || "",
      email: supplier.email || "", credit_limit: supplier.credit_limit || "0",
      payment_terms_days: String(supplier.payment_terms_days || 0), address: supplier.address || "",
    });
    setShowForm(true);
    setError("");
  };

  // إيقاف المورد أو إعادة تنشيطه دون حذف المستندات السابقة.
  const toggleSupplierActive = async (supplier: Supplier) => {
    const action = supplier.is_active ? "إيقاف" : "إعادة تنشيط";
    if (!window.confirm("هل تريد " + action + " المورد \"" + supplier.name_ar + "\"؟ لن تُحذف أي مستندات أو حركات سابقة.")) return;
    setSaving(true);
    setError("");
    try { await api.updateSupplier(supplier.id, { is_active: !supplier.is_active }); await refresh(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "تعذر تغيير حالة المورد."); }
    finally { setSaving(false); }
  };

  return (
    <section className="work-panel customers-panel">
      <div className="work-panel-head">
        <div><h2>سجل الموردين</h2><p>بيانات الموردين والرقم الضريبي وحدود الائتمان وشروط السداد.</p></div>
        <CustomExcelExportButton resource="suppliers" companyId={companyId} />
        <button className="primary-button" type="button" disabled={!companyId} onClick={() => {
          if (showForm) { setShowForm(false); resetForm(); }
          else { resetForm(); setShowForm(true); }
        }}><span>＋</span>{showForm ? "إغلاق النموذج" : "إضافة مورد"}</button>
      </div>
      {error && <div className="error-banner">{error}</div>}
      {!companyId && <div className="table-empty">اختر شركة لعرض سجل الموردين.</div>}
      {showForm && companyId && <form className="customer-form" onSubmit={(event) => void submit(event)}>
        <div className="customer-form-wide"><strong>{editingId ? "تعديل بيانات المورد" : "إضافة مورد جديد"}</strong></div>
        <label>كود المورد<input required maxLength={40} disabled={saving || Boolean(editingId)} value={form.code} onChange={(event) => setForm({ ...form, code: event.target.value })} placeholder="SUP-001" /></label>
        <label>نوع المورد<select value={form.supplier_type} onChange={(event) => setForm({ ...form, supplier_type: event.target.value as "company" | "individual" })}><option value="company">شركة</option><option value="individual">فرد</option></select></label>
        <label>اسم المورد<input required value={form.name_ar} onChange={(event) => setForm({ ...form, name_ar: event.target.value })} /></label>
        <label>الرقم الضريبي<input value={form.tax_number} onChange={(event) => setForm({ ...form, tax_number: event.target.value })} /></label>
        <label>الهاتف<input value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} /></label>
        <label>المحمول<input value={form.mobile} onChange={(event) => setForm({ ...form, mobile: event.target.value })} /></label>
        <label>البريد الإلكتروني<input type="email" value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} /></label>
        <label>حد الائتمان<input type="number" min="0" step="0.01" value={form.credit_limit} onChange={(event) => setForm({ ...form, credit_limit: event.target.value })} /></label>
        <label>مدة السداد (يوم)<input type="number" min="0" max="32767" value={form.payment_terms_days} onChange={(event) => setForm({ ...form, payment_terms_days: event.target.value })} /></label>
        <label className="customer-form-wide">العنوان<textarea rows={2} value={form.address} onChange={(event) => setForm({ ...form, address: event.target.value })} /></label>
        <div className="customer-form-actions customer-form-wide"><button className="subtle-button" type="button" disabled={saving} onClick={() => { setShowForm(false); resetForm(); }}>إلغاء</button><button className="primary-button" type="submit" disabled={saving}>{saving ? "جارٍ الحفظ…" : <><AdmIcon name="save" size={16} /> {editingId ? "حفظ التعديلات" : "حفظ المورد"}</>}</button></div>
      </form>}
      {companyId && <>
        <div className="party-metrics">
          <div className="party-metric"><span>إجمالي الموردين</span><strong>{rows.length.toLocaleString("ar-EG")}</strong><small>كل السجلات</small></div>
          <div className="party-metric is-active"><span>موردون نشطون</span><strong>{activeCount.toLocaleString("ar-EG")}</strong><small>متاحون للتعامل</small></div>
          <div className="party-metric is-muted"><span>موردون موقوفون</span><strong>{inactiveCount.toLocaleString("ar-EG")}</strong><small>مع الاحتفاظ بالتاريخ</small></div>
        </div>
        <div className="customer-toolbar party-toolbar">
          <div className="customer-count">عرض <strong>{filtered.length.toLocaleString("ar-EG")}</strong> من {rows.length.toLocaleString("ar-EG")}</div>
          <input aria-label="بحث في الموردين" placeholder="ابحث بالاسم أو الكود أو الهاتف أو الرقم الضريبي…" value={search} onChange={(event) => setSearch(event.target.value)} />
          <select aria-label="تصفية حالة الموردين" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as "all" | "active" | "inactive")}>
            <option value="all">كل الحالات</option><option value="active">النشطون</option><option value="inactive">الموقوفون</option>
          </select>
          <button className="subtle-button" type="button" onClick={() => void refresh()} disabled={loading}>{loading ? "تحديث…" : <><AdmIcon name="refresh" size={16} /> تحديث</>}</button>
        </div>
        {loading && <div className="party-loading">جارٍ تحميل سجل الموردين…</div>}
        <div className="party-card-grid">
          {filtered.map((supplier) => <article className="party-record-card" key={supplier.id}>
            <div className="party-card-top">
              <div className="party-avatar supplier-avatar">{supplier.name_ar.trim().charAt(0) || "م"}</div>
              <div className="party-identity"><strong>{supplier.name_ar}</strong><span>{supplier.code} <i>•</i> {supplier.supplier_type === "company" ? "شركة" : "فرد"}</span></div>
              <span className={supplier.is_active ? "customer-status-active" : "customer-status-inactive"}>{supplier.is_active ? "نشط" : "موقوف"}</span>
            </div>
            <div className="party-card-details">
              <div><span>الهاتف</span><strong dir="ltr">{supplier.mobile || supplier.phone || "—"}</strong></div>
              <div><span>الرقم الضريبي</span><strong>{supplier.tax_number || "—"}</strong></div>
              <div><span>حد الائتمان</span><strong>{money(supplier.credit_limit)}</strong></div>
              <div><span>مدة السداد</span><strong>{supplier.payment_terms_days} يوم</strong></div>
            </div>
            <div className="party-card-actions">
              <span className="party-action-spacer"></span>
              <button className="subtle-button" type="button" disabled={saving} onClick={() => editSupplier(supplier)}><AdmIcon name="edit" size={16} /> تعديل</button>
              <button className="subtle-button" type="button" disabled={saving} onClick={() => void toggleSupplierActive(supplier)}><><AdmIcon name="disable" size={16} /> {supplier.is_active ? "إيقاف" : "تنشيط"}</></button>
            </div>
          </article>)}
          {!loading && filtered.length === 0 && <div className="party-empty"><strong>لا توجد نتائج</strong><span>غيّر كلمات البحث أو فلتر الحالة، أو أضف مورداً جديداً.</span></div>}
        </div>
      </>}
    </section>
  );
}
