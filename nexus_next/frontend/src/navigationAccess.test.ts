import { describe, expect, it } from "vitest";
import { filterNavigationForRole } from "./navigationAccess";

const sections = [
  "overview", "journals", "accounts", "customers", "sales-workflow",
  "suppliers", "purchasing", "inventory", "treasury", "fixed-assets",
  "hr", "trial-balance", "backup", "setup", "access", "about", "my-account",
].map((id) => ({ id }));

describe("role-based navigation", () => {
  it("limits accountants to accounting, finance and reporting screens", () => {
    const visible = filterNavigationForRole(sections, "accountant").map((item) => item.id);
    expect(visible).toContain("journals");
    expect(visible).toContain("trial-balance");
    expect(visible).toContain("treasury");
    expect(visible).not.toContain("sales-workflow");
    expect(visible).not.toContain("purchasing");
    expect(visible).not.toContain("hr");
    expect(visible).not.toContain("setup");
    expect(visible).not.toContain("access");
    expect(visible).not.toContain("backup");
  });

  it("keeps operational roles inside their assigned module", () => {
    expect(filterNavigationForRole(sections, "sales_officer").map((item) => item.id)).toEqual([
      "customers", "sales-workflow", "inventory", "about", "my-account",
    ]);
  });

  it("applies explicit module and screen view denials after role filtering", () => {
    const visible = filterNavigationForRole(sections, "accountant", {
      reports: ["view"],
      "screen:treasury": ["view"],
    }).map((item) => item.id);
    expect(visible).not.toContain("trial-balance");
    expect(visible).not.toContain("treasury");
    expect(visible).toContain("journals");
  });

  it("does not widen access for a role with no membership", () => {
    expect(filterNavigationForRole(sections, null).map((item) => item.id)).toEqual(
      sections.map((item) => item.id),
    );
  });
});
