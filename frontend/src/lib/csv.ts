/**
 * Safe CSV formatting with formula-injection neutralization (Task 7 Section C.5).
 * Cells starting with =, +, -, or @ are prefixed with a single quote so spreadsheet tools treat them as text.
 */

const FORMULA_PREFIXES = new Set(["=", "+", "-", "@"]);

export function sanitizeCsvCell(val: string | number | null | undefined): string {
  if (val === null || val === undefined) {
    return "Not available";
  }
  let str = String(val);
  if (str.length > 0 && FORMULA_PREFIXES.has(str[0]!)) {
    str = `'${str}`;
  }
  if (/[",\n\r]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

export function buildCsvDocument(
  headers: readonly string[],
  rows: readonly (readonly (string | number | null | undefined)[])[],
  provenanceNote?: string,
): string {
  const lines: string[] = [];
  if (provenanceNote) {
    lines.push(`# ${provenanceNote.replace(/[\r\n]+/g, " ")}`);
  }
  lines.push(headers.map(sanitizeCsvCell).join(","));
  for (const row of rows) {
    lines.push(row.map(sanitizeCsvCell).join(","));
  }
  return lines.join("\n");
}
