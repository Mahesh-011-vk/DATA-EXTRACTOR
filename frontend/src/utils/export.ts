const FORMULA_PREFIXES = ['=', '+', '-', '@', '\t', '\r'];

/**
 * Prefix spreadsheet formula starters with a single quote and apply RFC 4180 quoting.
 */
export function sanitizeCsvCell(value: unknown): string {
  const raw = value === null || value === undefined ? '' : String(value);
  const neutralized = raw.length > 0 && FORMULA_PREFIXES.includes(raw[0]) ? `'${raw}` : raw;
  const escaped = neutralized.replace(/"/g, '""');
  return `"${escaped}"`;
}

export function buildSafeCsvContent(rows: Array<[string, unknown]>): string {
  const lines = ['field,value'];
  for (const [key, value] of rows) {
    lines.push(`${sanitizeCsvCell(key)},${sanitizeCsvCell(value)}`);
  }
  return lines.join('\n');
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
