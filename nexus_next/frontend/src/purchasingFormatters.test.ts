import { describe, expect, it } from "vitest";
import {
  decimalToSixUnits,
  decimalToUnits,
  roundedShareUnits,
  statusPill,
  unitsToDecimal,
} from "./purchasingFormatters";

describe("purchasing formatting helpers", () => {
  it("parses four-decimal quantities without floating-point conversion", () => {
    expect(decimalToUnits("12.3456")).toBe(123456n);
    expect(decimalToUnits("12.34560")).toBe(123456n);
    expect(decimalToUnits("12.34567")).toBeNull();
    expect(decimalToUnits("-1")).toBeNull();
  });

  it("parses six-decimal values and rejects malformed input", () => {
    expect(decimalToSixUnits("0.123456")).toBe(123456n);
    expect(decimalToSixUnits("4")).toBe(4000000n);
    expect(decimalToSixUnits("4.1234567")).toBeNull();
    expect(decimalToSixUnits("abc")).toBeNull();
  });

  it("formats fixed four-decimal values", () => {
    expect(unitsToDecimal(123456n)).toBe("12.3456");
    expect(unitsToDecimal(0n)).toBe("0.0000");
  });

  it("rounds proportional shares using half-to-even", () => {
    expect(roundedShareUnits(100n, 1n, 3n)).toBe(33n);
    expect(roundedShareUnits(5n, 1n, 2n)).toBe(2n);
    expect(roundedShareUnits(3n, 1n, 2n)).toBe(2n);
  });

  it("maps known purchase statuses to their semantic classes", () => {
    expect(statusPill("approved")).toBe("status-pill accepted");
    expect(statusPill("partially_received")).toBe("status-pill partial");
    expect(statusPill("not-a-status")).toBe("status-pill unknown");
  });
});
