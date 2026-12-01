/*
 * سجل التدقيق: عرض أحداث المستخدمين مع التصفية بالتاريخ ونوع الإجراء.
 * هذه الشاشة للمتابعة والمراجعة ولا تنفذ تعديلات على السجلات المعروضة.
 */
import { useEffect, useState } from "react";
import { api, type AuditEvent } from "./api";
import AdmIcon from "./AdmIcon";

type AuditAction = "" | "create" | "update" | "delete" | "action";
const actionNames: Record<Exclude<AuditAction, "">, string> = {
  create: "إنشاء", update: "تعديل", delete: "حذف", action: "إجراء",
};

// شاشة سجل التدقيق مع فلاتر الفترة ونوع العملية وعرض تفاصيل الأحداث.
export default function AuditPanel({ companyId }: { companyId: number | null }) {
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(new Date().getFullYear() + "-01-01");
  const [to, setTo] = useState(today);
  const [action, setAction] = useState<AuditAction>("");
  const [actor, setActor] = useState("");
  const [objectId, setObjectId] = useState("");
  const [document, setDocument] = useState("");
  const [department, setDepartment] = useState("");
  const [resource, setResource] = useState("");
  const [items, setItems] = useState<AuditEvent[]>([]);
  const [count, setCount] = useState(0);
  const [page, setPage] = useState(1);
  const pageSize = 50;
  const pageCount = Math.max(1, Math.ceil(count / pageSize));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [historyFor, setHistoryFor] = useState<{ objectId: string; documentType: string; resource: string } | null>(null);
  const [historyItems, setHistoryItems] = useState<AuditEvent[]>([]);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyError, setHistoryError] = useState("");

  // إعادة الصفحة الأولى عند الانتقال إلى شركة أخرى.
  useEffect(() => { setPage(1); }, [companyId]);

  // إعادة تحميل سجل التدقيق عند تغير الشركة أو فلاتر الفترة ونوع الإجراء.
useEffect(() => {
    let cancelled = false;
    if (!companyId || from > to) {
      setItems([]);
      setCount(0);
      setBusy(false);
      return;
    }
    setBusy(true);
    setError("");
    api.auditEvents(companyId, from, to, action, pageSize, (page - 1) * pageSize, actor.trim(), objectId.trim(), resource.trim(), document.trim(), department.trim())
      .then(result => {
        if (!cancelled) {
          setItems(result.results);
          setCount(result.count);
        }
      })
      .catch(reason => {
        if (!cancelled) {
          setItems([]);
          setCount(0);
          setError(reason instanceof Error ? reason.message : "تعذر تحميل سجل المراجعة.");
        }
      })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
  }, [companyId, from, to, action, actor, objectId, resource, document, department, page]);

  // فتح سجل مستند محدد باستخدام نوع النموذج ومعرّفه معًا لمنع خلط سجلات متشابهة الأرقام.
  const openDocumentHistory = async (item: AuditEvent) => {
    const documentType = item.metadata?.document_type;
    if (!companyId || typeof documentType !== "string" || !item.object_id) return;
    setHistoryFor({ objectId: item.object_id, documentType, resource: item.resource });
    setHistoryItems([]);
    setHistoryError("");
    setHistoryBusy(true);
    try {
      const result = await api.documentAuditHistory(companyId, item.object_id, documentType);
      setHistoryItems(result.results);
    } catch (reason) {
      setHistoryError(reason instanceof Error ? reason.message : "تعذر تحميل سجل المستند.");
    } finally {
      setHistoryBusy(false);
    }
  };

  // تنسيق وقت الحدث للعرض بالتنسيق المحلي العربي.
const dateTime = (value: string) => new Date(value).toLocaleString("ar-EG", {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });

  // إظهار اسم الإجراء الفعلي من مسار العملية بدل الاكتفاء بكلمة "إجراء".
  const actionLabel = (event: AuditEvent) => {
    if (event.action !== "action") return actionNames[event.action] || event.action;
    const parts = event.resource.split("/").filter(Boolean);
    const endpoint = parts[parts.length - 1] || "";
    const labels: Record<string, string> = {
      post: "ترحيل", approve: "اعتماد", reject: "رفض", reverse: "عكس",
      confirm: "تأكيد", cancel: "إلغاء", submit: "إرسال للمراجعة",
      review: "مراجعة", receive: "استلام", dispatch: "شحن",
      deliver: "تسليم", pay: "سداد", settle: "تسوية", close: "إقفال",
      reopen: "إعادة فتح", accept: "قبول", decline: "رفض",
    };
    return labels[endpoint] || "إجراء";
  };

  // تحويل اسم نوع السجل البرمجي إلى تسمية مفهومة في واجهة المستخدم.
const resourceLabel = (resource: string) => {
    const approval = resource.match(/^approvals\/requests\/(\d+)\/(approve|reject)$/);
    if (approval) {
      return `طلبات الخصم · ${approval[2] === "approve" ? "اعتماد" : "رفض"} رقم ${approval[1]}`;
    }
    if (resource.startsWith("approvals/discount-policies")) return "إعدادات حدود الخصم";
    return resource;
  };

  return <section className="work-panel audit-panel">
    <div className="work-panel-head">
      <div>
        <h2>سجل المراجعة والتدقيق</h2>
        <p>تتبع محاولات الإنشاء والتعديل والحذف والإجراءات على بيانات الشركة، بما فيها المحاولات المرفوضة</p>
      </div>
      <span className="coming-soon">سجل للقراءة فقط</span>
    </div>
    {!companyId && <div className="empty-state">اختر الشركة لعرض سجل عملياتها.</div>}
    {companyId && <>
      <div className="asset-report-filters audit-filters">
        <label>من تاريخ<input type="date" value={from} max={to} onChange={event => { setFrom(event.target.value); setPage(1); }} /></label>
        <label>إلى تاريخ<input type="date" value={to} min={from} onChange={event => { setTo(event.target.value); setPage(1); }} /></label>
        <label>نوع العملية<select value={action} onChange={event => { setAction(event.target.value as AuditAction); setPage(1); }}>
          <option value="">كل العمليات</option>
          <option value="create">إنشاء</option><option value="update">تعديل</option>
          <option value="delete">حذف</option><option value="action">إجراء / ترحيل / اعتماد</option>
        </select></label>
        <label>الموظف<input value={actor} onChange={event => { setActor(event.target.value); setPage(1); }} placeholder="اسم المستخدم أو الموظف" /></label>
        <label>رقم السجل<input value={objectId} onChange={event => { setObjectId(event.target.value); setPage(1); }} placeholder="المعرّف الداخلي" /></label>
        <label>رقم المستند<input value={document} onChange={event => { setDocument(event.target.value); setPage(1); }} placeholder="مثل INV-2026-001" /></label>
        <label>القسم / المسار<input value={resource} onChange={event => { setResource(event.target.value); setPage(1); }} placeholder="مثل purchasing أو sales" /></label>
        <label>معرّف قسم الموارد البشرية<input value={department} onChange={event => { setDepartment(event.target.value); setPage(1); }} placeholder="اختياري" inputMode="numeric" /></label>
        <div className="audit-count">{busy ? "جارٍ التحميل…" : count.toLocaleString("ar-EG") + " سجل إجمالي"}</div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="data-table-wrap">
        <table>
          <thead><tr><th>التاريخ والوقت</th><th>المستخدم</th><th>العملية</th><th>المسار</th><th>رقم السجل</th><th>الفرع</th><th>النتيجة</th><th>تفاصيل التغيير</th><th>سجل المستند</th><th>عنوان الشبكة</th></tr></thead>
          <tbody>
            {items.map(item => <tr key={item.id}>
              <td className="audit-time">{dateTime(item.created_at)}</td><td>{item.actor}</td>
              <td>{actionLabel(item)}</td>
              <td title={item.resource}>{resourceLabel(item.resource)}</td><td>{item.object_id || "—"}</td>
              <td>{item.branch || "كل الشركة"}</td>
              <td><span className={item.succeeded ? "status-pill posted" : "status-pill reversed"}>{item.succeeded ? "نجاح " + item.status_code : "مرفوض " + item.status_code}</span></td>
              <td><details><summary>عرض التفاصيل</summary><pre dir="ltr">{JSON.stringify({ before: item.metadata?.before ?? {}, after: item.metadata?.after ?? {} }, null, 2)}</pre></details></td>
              <td>{typeof item.metadata?.document_type === "string" && item.object_id ? <button type="button" className="subtle-button" onClick={() => void openDocumentHistory(item)}>سجل المستند</button> : "—"}</td>
              <td className="code-cell" dir="ltr">{item.ip_address || "—"}</td>
            </tr>)}
            {!busy && !items.length && !error && <tr><td colSpan={10}>لا توجد عمليات مسجلة في الفترة المحددة أو لا تتوفر صلاحية عرض السجل.</td></tr>}
          </tbody>
        </table>
      </div>
      {historyFor && <section className="work-panel" aria-label="سجل إجراءات المستند">
        <div className="work-panel-head">
          <div><h3>سجل إجراءات المستند رقم {historyFor.objectId}</h3><p>{historyFor.documentType} · {historyFor.resource}</p></div>
          <button type="button" className="subtle-button" onClick={() => { setHistoryFor(null); setHistoryItems([]); }}>إغلاق السجل</button>
        </div>
        {historyBusy && <p>جارٍ تحميل سجل المستند…</p>}
        {historyError && <div className="error-banner">{historyError}</div>}
        {!historyBusy && !historyError && <div className="data-table-wrap"><table>
          <thead><tr><th>التاريخ والوقت</th><th>الموظف</th><th>الإجراء</th><th>المسار</th><th>النتيجة</th><th>قبل التغيير وبعده</th></tr></thead>
          <tbody>{historyItems.map(event => <tr key={event.id}>
            <td className="audit-time">{dateTime(event.created_at)}</td><td>{event.actor}</td>
            <td>{actionLabel(event)}</td><td>{resourceLabel(event.resource)}</td>
            <td><span className={event.succeeded ? "status-pill posted" : "status-pill reversed"}>{event.succeeded ? "نجاح" : "مرفوض"} · {event.status_code}</span></td>
            <td><details><summary>عرض</summary><pre dir="ltr">{JSON.stringify({ before: event.metadata?.before ?? {}, after: event.metadata?.after ?? {} }, null, 2)}</pre></details></td>
          </tr>)}
          {!historyItems.length && <tr><td colSpan={6}>لا توجد أحداث مرتبطة بهذا المستند في السجل.</td></tr>}</tbody>
        </table></div>}
      </section>}
      <div className="table-pagination" aria-label="التنقل بين صفحات سجل التدقيق">
        <span>عرض {(count ? (page - 1) * pageSize + 1 : 0).toLocaleString("ar-EG")}–{Math.min(page * pageSize, count).toLocaleString("ar-EG")} من {count.toLocaleString("ar-EG")}</span>
        <div className="table-pagination-actions">
          <button type="button" className="subtle-button" disabled={busy || page <= 1} onClick={() => setPage(value => Math.max(1, value - 1))}><AdmIcon name="reports" size={16} /> السابق</button>
          <span>صفحة {page.toLocaleString("ar-EG")} من {pageCount.toLocaleString("ar-EG")}</span>
          <button type="button" className="subtle-button" disabled={busy || page >= pageCount} onClick={() => setPage(value => Math.min(pageCount, value + 1))}>التالي <AdmIcon name="reports" size={16} /></button>
        </div>
      </div>
      <p className="asset-report-note">يعرض سجل التدقيق هوية المنفذ وبيانات المستند التشغيلية المسموح بها قبل التغيير وبعده. لا تُحفظ كلمات المرور أو محتويات الموارد البشرية الحساسة، والسجل للقراءة فقط.</p>
    </>}
  </section>;
}
