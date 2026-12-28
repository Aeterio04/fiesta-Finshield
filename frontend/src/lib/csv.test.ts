import { describe, expect, it } from "vitest";
import { buildCsvDocument, sanitizeCsvCell } from "./csv";

describe("sanitizeCsvCell and buildCsvDocument", () => {
  it("neutralizes spreadsheet formula prefixes (=, +, -, @) and quotes commas", () => {
    expect(sanitizeCsvCell("=cmd|'/C calc'!A0")).toBe("'=cmd|'/C calc'!A0");
    expect(sanitizeCsvCell("+SUM(A1:A2)")).toBe("'+SUM(A1:A2)");
    expect(sanitizeCsvCell("-10+20")).toBe("'-10+20");
    expect(sanitizeCsvCell("@mention")).toBe("'@mention");
    expect(sanitizeCsvCell("hello, world")).toBe('"hello, world"');
    expect(sanitizeCsvCell(null)).toBe("Not available");
  });

  it("includes provenance note header when provided", () => {
    const csv = buildCsvDocument(
      ["Seq", "Reason"],
      [[12, "=HYPERLINK(\"http://bad\")"]],
      "Source: Sample data",
    );
    expect(csv).toContain("# Source: Sample data");
    expect(csv).toContain("12,\"'=HYPERLINK(\"\"http://bad\"\")\"");
  });
});
