import { describe, expect, test } from "vitest";
import { fmtBytes, fmtDate, fmtDateTime, fmtMoney, statusClass } from "../format";

describe("fmtMoney", () => {
  test("formats numbers as currency", () => {
    expect(fmtMoney(1234.5)).toContain("1,234.5");
  });
  test("parses numeric strings", () => {
    expect(fmtMoney("99.9")).toContain("99.9");
  });
  test("null/undefined → 0 currency", () => {
    expect(fmtMoney(null)).toContain("0");
    expect(fmtMoney(undefined)).toContain("0");
  });
  test("NaN string → em dash", () => {
    expect(fmtMoney("not-a-number")).toBe("—");
  });
});

describe("fmtDate", () => {
  test("valid ISO date → localized short date", () => {
    const out = fmtDate("2026-01-15T00:00:00Z");
    expect(out).not.toBe("—");
    expect(out).toContain("2026");
  });
  test("null → em dash", () => {
    expect(fmtDate(null)).toBe("—");
  });
  test("invalid date → em dash", () => {
    expect(fmtDate("garbage")).toBe("—");
  });
});

describe("fmtDateTime", () => {
  test("valid date → month/day/time (no year by design)", () => {
    const out = fmtDateTime("2026-06-01T12:00:00Z");
    expect(out).not.toBe("—");
    expect(out).toContain("Jun");
    expect(out).toMatch(/\d{1,2}:\d{2}/);
  });
  test("null → em dash", () => {
    expect(fmtDateTime(undefined)).toBe("—");
  });
});

describe("fmtBytes", () => {
  test("zero → 0 B", () => {
    expect(fmtBytes(0)).toBe("0 B");
  });
  test("bytes stay in B", () => {
    expect(fmtBytes(512)).toBe("512 B");
  });
  test("KB scaling with one decimal below 10", () => {
    expect(fmtBytes(2048)).toBe("2.0 KB");
  });
  test("MB scaling", () => {
    expect(fmtBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
  test("null → em dash", () => {
    expect(fmtBytes(null)).toBe("—");
  });
});

describe("statusClass", () => {
  test("known status returns class string", () => {
    expect(statusClass("completed")).toContain("bg-zinc");
  });
  test("unknown status falls back to default", () => {
    expect(statusClass("definitely_not_a_status")).toBe(
      "bg-zinc-600/15 text-zinc-400 border-zinc-600/40"
    );
  });
  test("all STATUS_COLORS values are non-empty strings", async () => {
    const { STATUS_COLORS } = await import("../format");
    for (const [key, value] of Object.entries(STATUS_COLORS)) {
      expect(value, key).toBeTruthy();
      expect(typeof value).toBe("string");
    }
  });
});
