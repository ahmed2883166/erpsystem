export type StatusPresentation = { label: string; className: string };

const numeric = (value: string | number): number => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
};

export function invoicePaymentPresentation(
  status: string,
  balanceDue: string | number,
  paidTotal: string | number,
): StatusPresentation {
  if (status === "cancelled") return { label: "ملغاة", className: "status-pill cancelled" };
  if (status === "reversed") return { label: "معكوسة", className: "status-pill reversed" };
  if (status === "draft") return { label: "مسودة", className: "status-pill draft" };
  if (status !== "posted") return { label: status, className: "status-pill unknown" };

  if (numeric(balanceDue) <= 0) return { label: "مدفوعة بالكامل", className: "status-pill posted" };
  if (numeric(paidTotal) > 0) return { label: "مدفوعة جزئيًا", className: "status-pill partial" };
  return { label: "غير مسددة", className: "status-pill reversed" };
}

export function inventoryBalancePresentation(
  quantity: string | number,
  minimumStock: string | number,
  ageBand?: string | null,
): StatusPresentation {
  const available = numeric(quantity);
  const minimum = numeric(minimumStock);
  if (available <= 0) return { label: "غير متوفر", className: "status-pill reversed" };
  if (ageBand === "stagnant") return { label: "راكد", className: "status-pill stagnant" };
  if (minimum > 0 && available <= minimum) return { label: "يحتاج شراء", className: "status-pill draft" };
  return { label: "متاح", className: "status-pill posted" };
}
