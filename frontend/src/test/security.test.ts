import { describe, expect, it, vi } from 'vitest';
import { checkApiHealth } from '../api/client';
import { extractStructuredFields } from '../documentParser';
import { sanitizeSafeHttpUrl } from '../utils/url';
import { buildSafeCsvContent, sanitizeCsvCell } from '../utils/export';

describe('Frontend Stage 1 security helpers', () => {
  it('blocks javascript: and data: URI schemes in URL extraction', () => {
    expect(sanitizeSafeHttpUrl('javascript:alert(1)')).toBeNull();
    expect(sanitizeSafeHttpUrl('data:text/html,<script>alert(1)</script>')).toBeNull();
    expect(sanitizeSafeHttpUrl('https://nexusgroup.com/terms')).toBe('https://nexusgroup.com/terms');

    const fields = extractStructuredFields('Visit https://example.org/docs', 'doc.pdf', [
      'javascript:alert(document.cookie)',
      'https://valid.example.net/spec',
    ]);
    expect(fields.urls).toEqual(['https://example.org/docs', 'https://valid.example.net/spec']);
  });

  it('neutralizes CSV formula injection and properly quotes embedded commas/quotes', () => {
    expect(sanitizeCsvCell('=CMD("calc")')).toBe('"\'=CMD(""calc"")"');
    expect(sanitizeCsvCell('+SUM(A1:A2)')).toBe('"\'+SUM(A1:A2)"');
    expect(sanitizeCsvCell('-1+1')).toBe('"\'-1+1"');
    expect(sanitizeCsvCell('@HYPERLINK("http://evil")')).toBe('"\'@HYPERLINK(""http://evil"")"');

    const csv = buildSafeCsvContent([
      ['filename', '=evil.csv'],
      ['note', 'hello, "world"'],
    ]);
    expect(csv).toContain('"\'=evil.csv"');
    expect(csv).toContain('"hello, ""world"""');
  });

  it('rejects HTML SPA fallback responses in checkApiHealth and requires valid JSON status ok', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    fetchSpy.mockResolvedValueOnce(
      new Response('<!doctype html><html></html>', {
        status: 200,
        headers: { 'Content-Type': 'text/html' },
      }),
    );
    expect(await checkApiHealth()).toBe(false);

    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    expect(await checkApiHealth()).toBe(true);
    fetchSpy.mockRestore();
  });
});
