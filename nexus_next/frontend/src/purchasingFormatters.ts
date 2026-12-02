/* أدوات عرض وحسابات مساعدة لدورة المشتريات؛ لا تتعامل مع بيانات قاعدة البيانات مباشرة. */
import { formatMoney } from "./formatters";

export const money = (value: string) => formatMoney(value);
export const decimalToUnits = (value: string): bigint | null => {
  const normalized = value.trim();
  if (!/^\d+(?:\.\d+)?$/.test(normalized)) return null;
  const [whole, fraction = ""] = normalized.split(".");
  if (fraction.length > 4 && /[^0]/.test(fraction.slice(4))) return null;
  return BigInt(whole) * 10000n + BigInt((fraction.slice(0, 4) + "0000").slice(0, 4));
};
export const decimalToSixUnits = (value: string): bigint | null => {
  const normalized = value.trim();
  if (!/^\\d+(?:\\.\\d+)?$/.test(normalized)) return null;
  const [whole, fraction = ""] = normalized.split(".");
  if (fraction.length > 6) return null;
  return BigInt(whole) * 1000000n + BigInt(fraction.padEnd(6, "0"));
};
export const unitsToDecimal = (value: bigint): string =>
  `${value / 10000n}.${(value % 10000n).toString().padStart(4, "0")}`;
export const roundedShareUnits = (amount: bigint, weight: bigint, totalWeight: bigint): bigint => {
  const numerator = amount * weight;
  const quotient = numerator / totalWeight;
  const remainder = numerator % totalWeight;
  const doubled = remainder * 2n;
  return doubled > totalWeight || (doubled === totalWeight && quotient % 2n === 1n)
    ? quotient + 1n : quotient;
};

export const statusPill = (status: string) => `status-pill ${{ draft: "draft", submitted: "sent", approved: "accepted", rejected: "cancelled", converted: "posted", open: "sent", closed: "cancelled", awarded: "accepted", posted: "posted", reversed: "reversed", confirmed: "sent", partially_received: "partial", received: "accepted", cancelled: "cancelled", partial: "partial" } as Record<string, string>}[status] || "unknown"}`;
