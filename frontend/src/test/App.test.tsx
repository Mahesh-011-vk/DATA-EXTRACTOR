import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import App from '../App';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function makeDoc(overrides: Partial<Record<string, unknown>> = {}) {
  const id = (overrides.id as string) || 'doc-1';
  return {
    id,
    org_id: 'org-1',
    department_id: 'dept-1',
    department_name: 'Engineering',
    department_code: 'ENG',
    owner_id: 'user-1',
    owner_name: 'Alice Admin',
    title: 'Sample Invoice',
    category: 'Invoices',
    original_filename: 'invoice.txt',
    classification_level: 'department',
    status: 'active',
    retention_until: null,
    legal_hold: false,
    created_at: '2026-12-01T10:00:00Z',
    updated_at: '2026-12-01T10:00:00Z',
    current_version: {
      id: `${id}-ver-1`,
      version_number: 1,
      original_filename: (overrides.original_filename as string) || 'invoice.txt',
      detected_mime: 'text/plain',
      file_ext: '.txt',
      size_bytes: 128,
      sha256_hash: 'deadbeef',
      malware_scan_status: 'clean',
      processing_status: 'indexed',
      extraction_method: 'utf8-text',
      page_count: 1,
      text_char_count: 85,
      created_at: '2026-12-01T10:00:00Z',
    },
    text: 'Customer: Acme Holdings\nInvoice: INV-2026-009\nContact: billing@acme.example\nTotal: $1,250.00',
    fields: {
      filename: (overrides.original_filename as string) || 'invoice.txt',
      names: ['Alice Admin'],
      emails: ['billing@acme.example'],
      phone_numbers: ['+1 415 555 0199'],
      addresses: ['100 Market St, San Francisco'],
      dates: ['2026-12-01'],
      currency_values: ['$1,250.00'],
      identifiers: ['INV-2026-009'],
      possible_headings: ['INVOICE'],
      urls: ['https://acme.example/portal'],
      line_count: 4,
      word_count: 10,
      preview: 'Customer: Acme Holdings',
      note: 'Extracted',
    },
    ...overrides,
  };
}

const ADMIN_USER = {
  id: 'user-1',
  org_id: 'org-1',
  organization_name: 'Acme Enterprise',
  organization_slug: 'acme-enterprise',
  department_id: 'dept-1',
  department_name: 'Engineering',
  department_code: 'ENG',
  email: 'alice@acme.example',
  full_name: 'Alice Admin',
  role: 'system_admin',
  is_active: true,
  preferences: { onboarding_completed: false, preferred_search_mode: 'hybrid' },
};

const EMPLOYEE_USER = {
  ...ADMIN_USER,
  id: 'user-2',
  email: 'bob@acme.example',
  full_name: 'Bob Employee',
  role: 'employee',
  preferences: { onboarding_completed: true, preferred_search_mode: 'hybrid' },
};

function makeReadyPayload(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    status: 'ok',
    components: {
      database: { status: 'ok', dialect: 'postgresql', pgvector: true },
      storage: { status: 'ok' },
      redis: { status: 'ok' },
      workers: { status: 'ok', active_workers: 2 },
      malware_scanner: { status: 'ok' },
      search_index: { status: 'ok', indexed_chunks: 12 },
      ai_provider: {
        provider: 'ollama',
        rag_enabled: true,
        embedding_model: 'bge-m3',
        chat_model: 'qwen3.5:4b',
        runtime: {
          status: 'ok',
          embedding_model_installed: true,
          chat_model_installed: true,
        },
        ...((overrides.ai_provider as Record<string, unknown>) || {}),
      },
      ...overrides,
    },
  };
}

function getHeaderValue(init: RequestInit | undefined, name: string): string | null {
  if (!init?.headers) return null;
  if (init.headers instanceof Headers) {
    return init.headers.get(name);
  }
  if (Array.isArray(init.headers)) {
    const found = init.headers.find(([k]) => k.toLowerCase() === name.toLowerCase());
    return found ? found[1] : null;
  }
  const record = init.headers as Record<string, string>;
  const matchKey = Object.keys(record).find((k) => k.toLowerCase() === name.toLowerCase());
  return matchKey ? record[matchKey] : null;
}

describe('Enterprise Document Intelligence UX', () => {
  beforeEach(() => {
    document.cookie = 'de_csrf=csrf-test-token; path=/';
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-url');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    document.cookie = 'de_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
  });

  it('requires authentication, uploads clean files with CSRF, exports CSV/JSON/TXT, and clears session on 401', async () => {
    let authenticated = false;
    let docList = [makeDoc({ id: 'doc-initial', original_filename: 'welcome-policy.pdf', category: 'Policies' })];
    let uploadHeaders: string | null = null;
    let anchorClicks = 0;

    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {
        anchorClicks += 1;
      });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/health/live')) return jsonResponse({ status: 'ok' });
      if (url.endsWith('/api/v1/health/ready')) return jsonResponse(makeReadyPayload());
      if (url.endsWith('/api/v1/auth/me')) {
        return authenticated ? jsonResponse(ADMIN_USER) : jsonResponse({ detail: 'Not authenticated' }, 401);
      }
      if (url.endsWith('/api/v1/auth/login') && method === 'POST') {
        authenticated = true;
        return jsonResponse({ user: ADMIN_USER, csrf_token: 'csrf-test-token' });
      }
      if (url.endsWith('/api/v1/documents/stats')) {
        return jsonResponse({
          total_accessible: docList.length,
          indexed_count: docList.filter((d) => d.current_version.processing_status === 'indexed').length,
          processing_count: 0,
          failed_count: 0,
          quarantined_count: 0,
          can_view_quarantined: true,
        });
      }
      if (url.includes('/api/v1/documents?') || url.endsWith('/api/v1/documents')) {
        if (method === 'GET') {
          return jsonResponse({ items: docList, total: docList.length });
        }
        if (method === 'POST') {
          uploadHeaders = getHeaderValue(init, 'X-CSRF-Token');
          const uploaded = makeDoc({
            id: 'doc-uploaded',
            original_filename: 'q4-invoice.txt',
            category: 'Invoices',
            current_version: {
              id: 'ver-u1',
              version_number: 1,
              original_filename: 'q4-invoice.txt',
              detected_mime: 'text/plain',
              file_ext: '.txt',
              size_bytes: 256,
              sha256_hash: 'cafe1234',
              malware_scan_status: 'clean',
              processing_status: 'indexed',
              extraction_method: 'utf8-text',
              page_count: 1,
              text_char_count: 85,
              created_at: '2026-12-03T10:00:00Z',
            },
            latest_ingestion_job: {
              id: 'job-u1',
              status: 'indexed',
              current_stage: 'indexed',
              progress_pct: 100,
              error_category: null,
              error_detail: null,
              updated_at: '2026-12-03T10:00:00Z',
            },
          });
          docList = [uploaded, ...docList];
          return jsonResponse(uploaded, 201);
        }
      }
      if (url.endsWith('/api/v1/documents/doc-uploaded') || url.endsWith('/api/v1/documents/doc-initial')) {
        const match = url.endsWith('doc-uploaded') ? docList[0] : docList[docList.length - 1];
        return jsonResponse(match);
      }
      if (url.endsWith('/api/v1/admin/departments')) {
        return jsonResponse([{ id: 'dept-1', name: 'Engineering', code: 'ENG' }]);
      }
      if (url.endsWith('/api/v1/conversations')) return jsonResponse([]);
      if (url.endsWith('/api/v1/search/history')) return jsonResponse([]);
      if (url.includes('/api/v1/documents/') && url.endsWith('/reindex')) {
        return jsonResponse({ detail: 'Session expired' }, 401);
      }
      return jsonResponse({}, 404);
    });

    render(<App />);

    expect(await screen.findByRole('heading', { name: /Enterprise Sign In/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Upload Documents/i })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Work Email/i), { target: { value: 'alice@acme.example' } });
    fireEvent.change(screen.getByLabelText(/^Password$/i), { target: { value: 'AdminPass123!@#' } });
    fireEvent.click(screen.getByRole('button', { name: /^Sign In$/i }));

    expect(await screen.findByRole('heading', { name: /Welcome back, Alice/i })).toBeInTheDocument();
    expect(screen.getByText('Acme Enterprise')).toBeInTheDocument();

    // Open Upload dialog from Dashboard quick action
    const quickUploadBtn = screen.getAllByRole('button', { name: /Upload Documents/i })[0];
    fireEvent.click(quickUploadBtn);

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Security Scanning & Processing/i)).toBeInTheDocument();

    const fileInput = dialog.querySelector('input[type="file"]') as HTMLInputElement;
    const cleanFile = new File(['Customer: Acme\nInvoice: INV-2026-009'], 'q4-invoice.txt', { type: 'text/plain' });
    fireEvent.change(fileInput, { target: { files: [cleanFile] } });
    fireEvent.change(within(dialog).getByLabelText(/Document Category/i), { target: { value: 'Invoices' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Upload & Process \(1\)/i }));

    await waitFor(() => expect(uploadHeaders).toBe('csrf-test-token'));
    expect(await within(dialog).findByText(/Indexed & ready for search/i)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: /^Done$/i }));

    // Navigate to Extracted Data and verify Structured Information + Extracted Text + CSV/JSON/TXT exports
    const nav = screen.getByRole('navigation', { name: /Workspace/i });
    fireEvent.click(within(nav).getByRole('button', { name: /Extracted Data/i }));

    expect(await screen.findByRole('heading', { name: /Extracted Data/i, level: 2 })).toBeInTheDocument();
    expect(screen.getByText('billing@acme.example')).toBeInTheDocument();
    expect(screen.getByText('INV-2026-009')).toBeInTheDocument();
    expect(screen.getByText('$1,250.00')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Export CSV/i }));
    fireEvent.click(screen.getByRole('button', { name: /Export JSON/i }));
    fireEvent.click(screen.getByRole('button', { name: /Download TXT/i }));
    expect(anchorClicks).toBe(3);

    fireEvent.click(screen.getByRole('tab', { name: /Extracted Text/i }));
    expect(await screen.findByText(/Customer: Acme Holdings/i)).toBeInTheDocument();

    // 401 expiration handling via My Documents context menu action
    fireEvent.click(within(nav).getByRole('button', { name: /My Documents/i }));
    expect(await screen.findByRole('heading', { name: /My Documents/i, level: 2 })).toBeInTheDocument();
    authenticated = false;
    fireEvent.click(screen.getAllByRole('button', { name: /More actions for/i })[0]);
    const ctxMenu1 = await screen.findByRole('menu');
    fireEvent.click(within(ctxMenu1).getByRole('menuitem', { name: /Reindex/i }));

    expect(await screen.findByRole('heading', { name: /Enterprise Sign In/i })).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/Session expired/i);
    clickSpy.mockRestore();
  });

  it('rejects disallowed upload files without local fallback and blocks preview/download on quarantined files', async () => {
    const quarantinedDoc = makeDoc({
      id: 'doc-q',
      original_filename: 'suspect-payload.pdf',
      status: 'quarantined',
      text: null,
      fields: null,
      current_version: {
        id: 'ver-q',
        version_number: 1,
        original_filename: 'suspect-payload.pdf',
        mime_type: 'application/pdf',
        size_bytes: 512,
        extraction_status: 'blocked_quarantine',
        extraction_method: 'clamav',
        processing_status: 'blocked_quarantine',
        last_error: 'Malware detected',
        created_at: '2026-12-03T11:00:00Z',
      },
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/health/live')) return jsonResponse({ status: 'ok' });
      if (url.endsWith('/api/v1/health/ready')) return jsonResponse(makeReadyPayload());
      if (url.endsWith('/api/v1/auth/me')) return jsonResponse(ADMIN_USER);
      if (url.endsWith('/api/v1/documents/stats')) {
        return jsonResponse({
          total_accessible: 1,
          indexed_count: 0,
          processing_count: 0,
          failed_count: 0,
          quarantined_count: 1,
          can_view_quarantined: true,
        });
      }
      if (url.includes('/api/v1/documents?') || url.endsWith('/api/v1/documents')) {
        if (method === 'POST') {
          return jsonResponse({ detail: 'Unsupported MIME type.' }, 415);
        }
        return jsonResponse({ items: [quarantinedDoc], total: 1 });
      }
      if (url.endsWith('/api/v1/documents/doc-q')) {
        return jsonResponse(quarantinedDoc);
      }
      if (url.endsWith('/api/v1/admin/departments')) {
        return jsonResponse([{ id: 'dept-1', name: 'Engineering', code: 'ENG' }]);
      }
      if (url.endsWith('/api/v1/conversations')) return jsonResponse([]);
      return jsonResponse({}, 200);
    });

    render(<App />);
    expect(await screen.findByRole('heading', { name: /Welcome back, Alice/i })).toBeInTheDocument();
    expect(screen.getAllByText(/Quarantined/i).length).toBeGreaterThanOrEqual(1);

    // Check Upload rejection error
    fireEvent.click(screen.getAllByRole('button', { name: /Upload Documents/i })[0]);
    const dialog = await screen.findByRole('dialog');
    const fileInput = dialog.querySelector('input[type="file"]') as HTMLInputElement;
    const validExtWrongMime = new File(['MZ...'], 'masked.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [validExtWrongMime] } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Upload & Process/i }));
    expect(await within(dialog).findByText(/Unsupported MIME type/i)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole('button', { name: /^Done$/i }));

    // Check Quarantined row in My Documents shows only Preview (Open/Download/Menu blocked cleanly)
    const nav = screen.getByRole('navigation', { name: /Workspace/i });
    fireEvent.click(within(nav).getByRole('button', { name: /My Documents/i }));
    expect(await screen.findByText('suspect-payload.pdf')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /^Open$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Download/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Preview/i }));
    const previewDialog = await screen.findByRole('dialog');
    expect(await within(previewDialog).findByText(/security quarantine/i)).toBeInTheDocument();
    expect(within(previewDialog).queryByRole('link', { name: /Download Original/i })).not.toBeInTheDocument();
  });

  it('supports My Documents access sharing, versions, and safe deletion confirmation', async () => {
    let docs = [makeDoc({ id: 'doc-manage', original_filename: 'vendor-msa.pdf', category: 'Contracts' })];
    let policies: Array<Record<string, unknown>> = [];
    let deleteCalled = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/health/live')) return jsonResponse({ status: 'ok' });
      if (url.endsWith('/api/v1/health/ready')) return jsonResponse(makeReadyPayload());
      if (url.endsWith('/api/v1/auth/me')) return jsonResponse(ADMIN_USER);
      if (url.endsWith('/api/v1/documents/stats')) {
        return jsonResponse({
          total_accessible: docs.length,
          indexed_count: docs.length,
          processing_count: 0,
          failed_count: 0,
          quarantined_count: 0,
          can_view_quarantined: true,
        });
      }
      if (url.includes('/api/v1/documents?')) return jsonResponse({ items: docs, total: docs.length });
      if (url.endsWith('/api/v1/documents/principals')) {
        return jsonResponse({
          users: [{ id: 'user-2', email: 'bob@acme.example', full_name: 'Bob Employee' }],
          departments: [{ id: 'dept-1', name: 'Engineering', code: 'ENG' }],
          groups: [],
        });
      }
      if (url.endsWith('/api/v1/documents/doc-manage/policies')) {
        if (method === 'POST') {
          const created = {
            id: 'pol-1',
            document_id: 'doc-manage',
            principal_type: 'user',
            principal_id: 'user-2',
            permission: 'read',
          };
          policies = [created];
          return jsonResponse(created, 201);
        }
        return jsonResponse(policies);
      }
      if (url.endsWith('/api/v1/documents/doc-manage/versions')) {
        return jsonResponse([docs[0].current_version]);
      }
      if (url.endsWith('/api/v1/documents/doc-manage') && method === 'DELETE') {
        deleteCalled = true;
        docs = [];
        return jsonResponse({ message: 'Document permanently deleted.' }, 200);
      }
      if (url.endsWith('/api/v1/admin/departments')) {
        return jsonResponse([{ id: 'dept-1', name: 'Engineering', code: 'ENG' }]);
      }
      if (url.endsWith('/api/v1/conversations')) return jsonResponse([]);
      return jsonResponse({}, 200);
    });

    render(<App />);
    const nav = await screen.findByRole('navigation', { name: /Workspace/i });
    fireEvent.click(within(nav).getByRole('button', { name: /My Documents/i }));

    expect(await screen.findByText('vendor-msa.pdf')).toBeInTheDocument();
    // Primary row actions are strictly Preview & Open; secondary actions live inside context menu
    expect(screen.getByRole('button', { name: /^Preview$/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /^Open$/i })).toHaveAttribute(
      'href',
      expect.stringContaining('/api/v1/documents/doc-manage/download'),
    );
    expect(screen.queryByRole('button', { name: /^Access$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Delete vendor-msa\.pdf/i })).not.toBeInTheDocument();

    // Open Manage Access from context menu and grant read to Bob Employee
    fireEvent.click(screen.getByRole('button', { name: /More actions for vendor-msa\.pdf/i }));
    let menu = await screen.findByRole('menu');
    fireEvent.click(within(menu).getByRole('menuitem', { name: /Manage Access/i }));
    const accessDialog = await screen.findByRole('dialog');
    expect(await within(accessDialog).findByText(/Explicit Grants \(0\)/i)).toBeInTheDocument();
    fireEvent.click(within(accessDialog).getByRole('button', { name: /Grant Access/i }));
    expect(await within(accessDialog).findByText(/Explicit Grants \(1\)/i)).toBeInTheDocument();
    expect(within(accessDialog).getAllByText(/Bob Employee/i).length).toBeGreaterThanOrEqual(2);
    fireEvent.click(within(accessDialog).getByRole('button', { name: /^Close /i }));

    // Open Versions dialog from context menu
    fireEvent.click(screen.getByRole('button', { name: /More actions for vendor-msa\.pdf/i }));
    menu = await screen.findByRole('menu');
    fireEvent.click(within(menu).getByRole('menuitem', { name: /Versions/i }));
    const verDialog = await screen.findByRole('dialog');
    expect(await within(verDialog).findByText(/Version 1/i)).toBeInTheDocument();
    fireEvent.click(within(verDialog).getByRole('button', { name: /^Close /i }));

    // Delete with confirmation dialog via context menu
    fireEvent.click(screen.getByRole('button', { name: /More actions for vendor-msa\.pdf/i }));
    menu = await screen.findByRole('menu');
    fireEvent.click(within(menu).getByRole('menuitem', { name: /Delete Permanently/i }));
    const deleteDialog = await screen.findByRole('dialog');
    expect(within(deleteDialog).getByText(/Delete document permanently\?/i)).toBeInTheDocument();
    fireEvent.click(within(deleteDialog).getByRole('button', { name: /Confirm Delete/i }));

    await waitFor(() => expect(deleteCalled).toBe(true));
    expect(await screen.findByText(/No accessible documents match your current filters/i)).toBeInTheDocument();
  });

  it('hides Administration and diagnostics from employee users and supports Find Documents & Ask AI grounded flows', async () => {
    const activeDoc = makeDoc({ id: 'doc-rag', original_filename: 'msa-policy.pdf', title: 'MSA Policy' });
    let failChat503 = false;
    let chatTurn = 0;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/health/live')) return jsonResponse({ status: 'ok' });
      if (url.endsWith('/api/v1/health/ready')) return jsonResponse(makeReadyPayload());
      if (url.endsWith('/api/v1/auth/me')) return jsonResponse(EMPLOYEE_USER);
      if (url.endsWith('/api/v1/documents/stats')) {
        return jsonResponse({
          total_accessible: 1,
          indexed_count: 1,
          processing_count: 0,
          failed_count: 0,
          quarantined_count: 0,
          can_view_quarantined: false,
        });
      }
      if (url.includes('/api/v1/documents?')) return jsonResponse({ items: [activeDoc], total: 1 });
      if (url.endsWith('/api/v1/documents/doc-rag')) return jsonResponse(activeDoc);
      if (url.endsWith('/api/v1/admin/departments')) {
        return jsonResponse([{ id: 'dept-1', name: 'Engineering', code: 'ENG' }]);
      }
      if (url.endsWith('/api/v1/conversations')) return jsonResponse([]);
      if (url.endsWith('/api/v1/search/history')) {
        return jsonResponse([
          { id: 'h-1', query_text: 'termination notice period', mode: 'hybrid', created_at: '2026-12-03T09:00:00Z' },
        ]);
      }
      if (url.endsWith('/api/v1/search') && method === 'POST') {
        return jsonResponse({
          query: 'termination notice',
          mode: 'hybrid',
          total: 1,
          retrieval_latency_ms: 21,
          embedding_latency_ms: 8,
          semantic_candidate_count: 1,
          keyword_candidate_count: 1,
          reranker_active: false,
          reranker_provider: 'noop',
          reranker_reason: 'disabled',
          results: [
            {
              chunk_id: 'chunk-1',
              document_id: 'doc-rag',
              version_id: 'doc-rag-ver-1',
              version_number: 1,
              filename: 'msa-policy.pdf',
              document_title: 'MSA Policy',
              classification_level: 'department',
              department_id: 'dept-1',
              page_start: 4,
              page_end: 4,
              sheet_name: null,
              section_heading: 'Termination',
              snippet: 'Either party may terminate with 30 days written notice.',
              rrf_score: 0.032,
              vector_score: 0.91,
              keyword_rank: 1,
              rerank_score: null,
              semantic_rank: 1,
            },
          ],
        });
      }
      if (url.endsWith('/api/v1/chat') && method === 'POST') {
        if (failChat503) {
          return jsonResponse({ detail: 'Model qwen3.5:4b not found in local Ollama.' }, 503);
        }
        chatTurn += 1;
        if (chatTurn === 1) {
          return jsonResponse({
            conversation_id: 'conv-1',
            message_id: 'msg-1',
            answer: 'Written notice is required 30 days prior to termination [1].',
            grounded: true,
            confidence: 'high',
            conflicts_detected: ['MSA Policy says 30 days whereas Addendum B states 60 days.'],
            citations: [
              {
                chunk_id: 'chunk-1',
                document_id: 'doc-rag',
                version_id: 'doc-rag-ver-1',
                version_number: 1,
                filename: 'msa-policy.pdf',
                page_start: 4,
                page_end: 4,
                sheet_name: null,
                section_heading: 'Termination',
                snippet: 'Either party may terminate with 30 days written notice.',
                accessible: true,
              },
            ],
            model_used: 'qwen3.5:4b',
            retrieval_latency_ms: 19,
            generation_latency_ms: 420,
          });
        }
        return jsonResponse({
          conversation_id: 'conv-1',
          message_id: 'msg-2',
          answer: 'The uploaded files do not state the holiday bonus formula.',
          grounded: false,
          confidence: 'low',
          conflicts_detected: [],
          citations: [],
          model_used: 'qwen3.5:4b',
          retrieval_latency_ms: 14,
          generation_latency_ms: 210,
        });
      }
      if (url.endsWith('/api/v1/conversations/conv-1')) {
        return jsonResponse({
          id: 'conv-1',
          title: 'Termination Notice Question',
          scope_document_ids: [],
          created_at: '2026-12-03T10:00:00Z',
          updated_at: '2026-12-03T10:01:00Z',
          messages: [],
        });
      }
      return jsonResponse({}, 200);
    });

    render(<App />);
    const nav = await screen.findByRole('navigation', { name: /Workspace/i });
    expect(within(nav).queryByRole('button', { name: /^Administration$/i })).not.toBeInTheDocument();

    // Find Documents flow
    fireEvent.click(within(nav).getByRole('button', { name: /Find Documents/i }));
    expect(await screen.findByRole('heading', { name: /Find Documents/i, level: 2 })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /termination notice period/i })).toBeInTheDocument();
    expect(screen.getByText(/Advanced Search & Filters/i)).toBeInTheDocument();

    fireEvent.change(screen.getByPlaceholderText(/Search for a contract, invoice, employee policy/i), {
      target: { value: 'termination notice' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^Search$/i }));

    expect(await screen.findByText(/Either party may terminate with 30 days written notice/i)).toBeInTheDocument();
    expect(screen.getByText(/Strong match/i)).toBeInTheDocument();
    // Admin diagnostics checkbox stays inside Advanced Search & hidden for regular employee role
    expect(screen.queryByLabelText(/Show retrieval diagnostics/i)).not.toBeInTheDocument();

    // Ask AI flow
    fireEvent.click(within(nav).getByRole('button', { name: /Ask AI/i }));
    expect(await screen.findByRole('heading', { name: /Ask questions about your company's documents\./i })).toBeInTheDocument();

    const mainPane = screen.getByRole('main');
    const textarea = screen.getByPlaceholderText(/Ask a question across your company's documents/i);
    fireEvent.change(textarea, { target: { value: 'What is the termination notice period?' } });
    fireEvent.click(within(mainPane).getByRole('button', { name: /^Ask AI$/i }));

    expect(await screen.findByText(/Written notice is required 30 days prior to termination/i)).toBeInTheDocument();
    expect(screen.getByText(/Discrepancy Warning Across Documents:/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open original file/i })).toHaveAttribute(
      'href',
      expect.stringContaining('/api/v1/documents/doc-rag/download'),
    );

    // Click citation to open source preview dialog
    fireEvent.click(screen.getByRole('button', { name: /\[1\]/i }));
    const preview = await screen.findByRole('dialog');
    expect(await within(preview).findByText(/Either party|Customer: Acme Holdings/i)).toBeInTheDocument();
    fireEvent.click(within(preview).getByRole('button', { name: /^Close /i }));

    // Insufficient evidence refusal
    fireEvent.change(textarea, { target: { value: 'What is the holiday bonus formula?' } });
    fireEvent.click(within(mainPane).getByRole('button', { name: /^Ask AI$/i }));
    expect(await screen.findByText(/Insufficient Evidence/i)).toBeInTheDocument();

    // Missing Ollama 503 surfaces alert
    failChat503 = true;
    fireEvent.change(textarea, { target: { value: 'Another question' } });
    fireEvent.click(within(mainPane).getByRole('button', { name: /^Ask AI$/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/qwen3\.5:4b not found/i);
  });

  it('persists onboarding completion to backend preferences and renders 8 System Health services for admins', async () => {
    let savedPreferences: Record<string, unknown> | null = null;
    let prefCsrf: string | null = null;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();

      if (url.endsWith('/api/v1/health/live')) return jsonResponse({ status: 'ok' });
      if (url.endsWith('/api/v1/health/ready')) {
        return jsonResponse(
          makeReadyPayload({
            workers: { status: 'degraded', active_workers: 0 },
            malware_scanner: { status: 'unavailable' },
          }),
        );
      }
      if (url.endsWith('/api/v1/auth/me')) return jsonResponse(ADMIN_USER);
      if (url.endsWith('/api/v1/auth/preferences') && method === 'PATCH') {
        prefCsrf = getHeaderValue(init, 'X-CSRF-Token');
        savedPreferences = JSON.parse(String(init?.body || '{}'));
        return jsonResponse({ preferences: { onboarding_completed: true, preferred_search_mode: 'hybrid' } });
      }
      if (url.endsWith('/api/v1/documents/stats')) {
        return jsonResponse({
          total_accessible: 0,
          indexed_count: 0,
          processing_count: 0,
          failed_count: 0,
          quarantined_count: 0,
          can_view_quarantined: true,
        });
      }
      if (url.includes('/api/v1/documents?')) return jsonResponse({ items: [], total: 0 });
      if (url.endsWith('/api/v1/admin/departments')) return jsonResponse([{ id: 'dept-1', name: 'Engineering', code: 'ENG' }]);
      if (url.endsWith('/api/v1/conversations')) return jsonResponse([]);
      if (url.endsWith('/api/v1/admin/overview')) {
        return jsonResponse({
          organization_name: 'Acme Enterprise',
          users_count: 2,
          departments_count: 1,
          groups_count: 0,
          documents_count: 0,
          indexed_jobs: 0,
          failed_jobs: 0,
          roles: [{ id: 'r1', name: 'system_admin', description: 'Full organization admin' }],
          classification_rules: [
            { level: 'public_internal', label: 'Company Internal', description: 'Visible to all signed-in org users' },
          ],
        });
      }
      if (url.endsWith('/api/v1/admin/users')) return jsonResponse([ADMIN_USER]);
      if (url.endsWith('/api/v1/admin/groups')) return jsonResponse([]);
      if (url.endsWith('/api/v1/admin/jobs')) return jsonResponse([]);
      if (url.endsWith('/api/v1/admin/audit-logs')) return jsonResponse([]);
      return jsonResponse({}, 200);
    });

    render(<App />);
    const nav = await screen.findByRole('navigation', { name: /Workspace/i });

    // Help & Onboarding preference persistence
    fireEvent.click(within(nav).getByRole('button', { name: /Help & Getting Started/i }));
    expect(await screen.findByRole('heading', { name: /Help & Getting Started/i, level: 2 })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Launch Interactive Guide/i }));
    const tourDialog = await screen.findByRole('dialog');
    fireEvent.click(within(tourDialog).getByRole('button', { name: /Skip & Don't Show Automatically/i }));

    await waitFor(() => expect(prefCsrf).toBe('csrf-test-token'));
    expect(savedPreferences).toEqual({ onboarding_completed: true });

    // Administration System Health reflects all 8 services & real Degraded/Unavailable states
    fireEvent.click(within(nav).getByRole('button', { name: /^Administration$/i }));
    expect(await screen.findByRole('heading', { name: /Administration & System Health/i })).toBeInTheDocument();
    expect(screen.getByText('Backend API')).toBeInTheDocument();
    expect(screen.getByText('Database')).toBeInTheDocument();
    expect(screen.getByText('Redis')).toBeInTheDocument();
    expect(screen.getByText('Document processing workers')).toBeInTheDocument();
    expect(screen.getByText('Malware scanner')).toBeInTheDocument();
    expect(screen.getByText('AI Indexing Service')).toBeInTheDocument();
    expect(screen.getByText('AI Answer Assistant')).toBeInTheDocument();
    expect(screen.getByText('Search index')).toBeInTheDocument();
    expect(screen.getAllByText('Operational').length).toBeGreaterThanOrEqual(6);
    expect(screen.getAllByText('Degraded').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(1);
  });

  it('allows instant random workspace entry without email or password', async () => {
    let authenticated = false;
    const guestUser = {
      ...ADMIN_USER,
      id: 'ws-user-1',
      org_id: 'ws-org-1',
      email: 'guest-a1b2c3d4@workspace.local',
      full_name: 'Workspace A1B2C3D4',
      organization_name: 'Workspace A1B2C3D4',
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method || 'GET').toUpperCase();
      if (url.endsWith('/api/v1/health/live')) {
        return jsonResponse({ status: 'ok', instant_workspace_enabled: true });
      }
      if (url.endsWith('/api/v1/health/ready')) return jsonResponse(makeReadyPayload());
      if (url.endsWith('/api/v1/auth/me')) {
        return authenticated ? jsonResponse(guestUser) : jsonResponse({ detail: 'Not authenticated' }, 401);
      }
      if (url.endsWith('/api/v1/auth/workspace-access') && method === 'POST') {
        authenticated = true;
        return jsonResponse({ user: guestUser, csrf_token: 'csrf-ws-token' });
      }
      if (url.endsWith('/api/v1/documents/stats')) {
        return jsonResponse({
          total_accessible: 0,
          indexed_count: 0,
          processing_count: 0,
          failed_count: 0,
          quarantined_count: 0,
          can_view_quarantined: true,
        });
      }
      if (url.includes('/api/v1/documents')) return jsonResponse({ items: [], total: 0 });
      if (url.endsWith('/api/v1/admin/departments')) return jsonResponse([{ id: 'dept-ws', name: 'General', code: 'GEN' }]);
      if (url.endsWith('/api/v1/conversations')) return jsonResponse([]);
      return jsonResponse({}, 200);
    });

    render(<App />);
    const wsBtn = await screen.findByRole('button', { name: /Enter Random Workspace/i });
    fireEvent.click(wsBtn);

    expect(await screen.findByRole('heading', { name: /Welcome back, Workspace/i })).toBeInTheDocument();
    expect(screen.getAllByText('Workspace A1B2C3D4').length).toBeGreaterThanOrEqual(1);
  });
});
