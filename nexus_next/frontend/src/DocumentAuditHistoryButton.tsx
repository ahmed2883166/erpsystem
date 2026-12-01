import { useState } from "react";
import { api, type AuditEvent } from "./api";

type Props = { companyId: number | null; documentId: number | string; documentType: string };

const actionLabel = (event: AuditEvent) => {
  if (event.action === "create") return "إنشاء";
  if (event.action === "update") return "تعديل";
  if (event.action === "delete") return "حذف";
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

const dateTime = (value: string) => new Date(value).toLocaleString("ar-EG", {
  year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit",
});

// زر موحد يفتح السجل التاريخي غير القابل للتعديل للمستند المحدد.
export default function DocumentAuditHistoryButton({ companyId, documentId, documentType }: Props) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<AuditEvent[]>([]);
  const [count, setCount] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const showHistory = async () => {
    if (!companyId) return;
    setOpen(true);
    setBusy(true);
    setError("");
    setItems([]);
    try {
      const result = await api.documentAuditHistory(companyId, String(documentId), documentType, 100, 0);
      setItems(result.results);
      setCount(result.count);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحميل سجل إجراءات المستند.");
    } finally {
      setBusy(false);
    }
  };

  const loadMore = async () => {
    if (!companyId || busy || items.length >= count) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.documentAuditHistory(
        companyId, String(documentId), documentType, 100, items.length,
      );
      setItems(current => [...current, ...result.results]);
      setCount(result.count);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "تعذر تحميل بقية سجل الإجراءات.");
    } finally {
      setBusy(false);
    }
  };

  return <>
    <button type="button" className="subtle-button" disabled={!companyId} onClick={() => void showHistory()}>سجل الإجراءات</button>
    {open && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <section className="journal-modal" role="dialog" aria-modal="true" aria-label="سجل إجراءات المستند">
        <div className="modal-heading">
          <div><h2>سجل إجراءات المستند #{documentId}</h2><p>{documentType} · سجل تاريخي للقراءة فقط</p></div>
          <button type="button" className="icon-button" onClick={() => setOpen(false)} aria-label="إغلاق">×</button>
        </div>
        {busy && <div className="table-empty">جارٍ تحميل سجل الإجراءات…</div>}
        {error && <div className="error-banner">{error}</div>}
        {!busy && !error && <div className="data-table-wrap"><table>
          <thead><tr><th>التاريخ والوقت</th><th>الموظف</th><th>الإجراء</th><th>النتيجة</th><th>تفاصيل التغيير</th></tr></thead>
          <tbody>{items.map(event => <tr key={event.id}>
            <td>{dateTime(event.created_at)}</td><td>{event.actor}</td><td>{actionLabel(event)}</td>
            <td><span className={event.succeeded ? "status-pill posted" : "status-pill reversed"}>{event.succeeded ? "نجاح" : "مرفوض"} · {event.status_code}</span></td>
            <td><details><summary>عرض قبل / بعد</summary><pre dir="ltr">{JSON.stringify({ before: event.metadata?.before ?? {}, after: event.metadata?.after ?? {} }, null, 2)}</pre></details></td>
          </tr>)}
          {!items.length && <tr><td colSpan={5}>لا توجد إجراءات مسجلة لهذا المستند بعد.</td></tr>}</tbody>
        </table></div>}
        {!busy && !error && items.length < count && (
          <div className="modal-actions">
            <span>تم عرض {items.length} من {count}</span>
            <button type="button" className="subtle-button" onClick={() => void loadMore()}>تحميل المزيد</button>
          </div>
        )}
        <div className="modal-actions"><button type="button" className="subtle-button" onClick={() => setOpen(false)}>إغلاق</button></div>
      </section>
    </div>}
  </>;
}
