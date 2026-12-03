import { describe, expect, it } from "vitest";
import { companyAccessErrorMessage } from "./companyAccessErrors";

describe("company access guidance", () => {
  it("explains how to resolve a missing company membership without bypassing tenant isolation", () => {
    const message = companyAccessErrorMessage("لا تملك صلاحية الوصول إلى الشركة المحددة.");
    expect(message).toContain("تفعيل عضويتك");
    expect(message).toContain("حساب مدير الشركة");
    expect(message).toContain("لا يتم تجاوز عزل الشركات");
  });

  it("preserves unrelated API errors", () => {
    expect(companyAccessErrorMessage("تعذر تحميل البيانات.")).toBe("تعذر تحميل البيانات.");
  });
});
