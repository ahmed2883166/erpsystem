import { describe, expect, it } from "vitest";
import { inventoryBalancePresentation, invoicePaymentPresentation } from "./statusPresentation";

describe("invoice payment status presentation", () => {
  it("shows posted unpaid invoices as an outstanding warning", () => {
    expect(invoicePaymentPresentation("posted", "100", "0")).toEqual({
      label: "غير مسددة", className: "status-pill partial",
    });
  });
  it("shows partially paid invoices as amber", () => {
    expect(invoicePaymentPresentation("posted", "40", "60")).toEqual({
      label: "مدفوعة جزئيًا", className: "status-pill partial",
    });
  });
  it("shows fully paid invoices as green", () => {
    expect(invoicePaymentPresentation("posted", "0", "100")).toEqual({
      label: "مدفوعة بالكامل", className: "status-pill posted",
    });
  });
  it("keeps drafts and cancelled invoices distinct", () => {
    expect(invoicePaymentPresentation("draft", "100", "0").className).toBe("status-pill draft");
    expect(invoicePaymentPresentation("cancelled", "100", "0").className).toBe("status-pill cancelled");
  });
});

describe("inventory balance status presentation", () => {
  it("shows zero or negative stock as unavailable", () => {
    expect(inventoryBalancePresentation("0", "5", "stagnant")).toEqual({
      label: "غير متوفر", className: "status-pill reversed",
    });
  });
  it("shows positive stagnant stock in orange", () => {
    expect(inventoryBalancePresentation("8", "5", "stagnant")).toEqual({
      label: "راكد", className: "status-pill stagnant",
    });
  });
  it("shows low stock as reorder warning", () => {
    expect(inventoryBalancePresentation("3", "5", "active").className).toBe("status-pill draft");
  });
  it("shows healthy stock as available", () => {
    expect(inventoryBalancePresentation("8", "5", "active")).toEqual({
      label: "متاح", className: "status-pill posted",
    });
  });
});
