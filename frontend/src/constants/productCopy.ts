import type { DocumentRecord, SearchHit, SystemReadiness } from '../api/client';

export type NavSection =
  | 'dashboard'
  | 'documents'
  | 'search'
  | 'chat'
  | 'extracted'
  | 'admin'
  | 'help';

export const ADMIN_ROLES = new Set(['system_admin', 'department_admin', 'read_only_auditor']);

export function isAdminRole(role?: string | null): boolean {
  return Boolean(role && ADMIN_ROLES.has(role));
}

export function formatRoleLabel(role?: string | null): string {
  switch (role) {
    case 'system_admin':
      return 'System Administrator';
    case 'department_admin':
      return 'Department Manager';
    case 'document_manager':
      return 'Document Manager';
    case 'read_only_auditor':
      return 'Read-Only Auditor';
    case 'employee':
      return 'Employee';
    default:
      return role || 'Team Member';
  }
}

export const CLASSIFICATION_OPTIONS = [
  {
    value: 'public_internal',
    label: 'Company Internal',
    description: 'Internal: Intended for general use across all employees in your organization.',
  },
  {
    value: 'department',
    label: 'Department',
    description: 'Department: Shared with your department team and authorized leads.',
  },
  {
    value: 'confidential',
    label: 'Confidential',
    description: 'Confidential: Sensitive business records accessible only to owner, leads, and granted users.',
  },
  {
    value: 'restricted',
    label: 'Restricted',
    description: 'Restricted: Highly sensitive records limited strictly to explicit access grants.',
  },
] as const;

export function getClassificationMeta(level?: string | null) {
  return (
    CLASSIFICATION_OPTIONS.find((item) => item.value === level) ?? {
      value: level || 'department',
      label: level === 'public_internal' ? 'Company Internal' : (level || 'Department').replace(/_/g, ' '),
      description: 'Controlled by organization security policy.',
    }
  );
}

export type HumanStatusInfo = {
  key: 'uploaded' | 'scanning' | 'processing' | 'extracting' | 'indexing' | 'indexed' | 'failed' | 'quarantined';
  label: string;
  tone: 'success' | 'info' | 'warning' | 'danger' | 'neutral';
  progressPct: number | null;
  detail: string;
};

export function getHumanProcessingStatus(doc: DocumentRecord): HumanStatusInfo {
  const job = doc.latest_ingestion_job;
  const ver = doc.current_version;
  const isQuarantined =
    doc.status === 'quarantined' ||
    (ver !== null && ver.malware_scan_status !== 'clean') ||
    job?.status === 'quarantined';

  if (isQuarantined) {
    return {
      key: 'quarantined',
      label: 'Quarantined',
      tone: 'warning',
      progressPct: null,
      detail: 'Blocked by security scanning or awaiting scanner verification.',
    };
  }

  if (job?.status === 'failed' || ver?.processing_status === 'failed') {
    return {
      key: 'failed',
      label: 'Failed',
      tone: 'danger',
      progressPct: job?.progress_pct ?? null,
      detail: job?.error_detail || 'Automated processing did not complete cleanly. Try reindexing.',
    };
  }

  if (job?.status === 'indexed' || ver?.processing_status === 'indexed') {
    return {
      key: 'indexed',
      label: 'Indexed',
      tone: 'success',
      progressPct: 100,
      detail: 'Ready for AI search, grounded questions, and exports.',
    };
  }

  const stage = (job?.current_stage || ver?.processing_status || 'queued').toLowerCase();
  if (stage === 'indexing') {
    return {
      key: 'indexing',
      label: 'Creating search index',
      tone: 'info',
      progressPct: job?.progress_pct ?? 90,
      detail: 'Saving searchable passages into your company index.',
    };
  }
  if (stage === 'chunking' || stage === 'embedding' || stage === 'extracted') {
    return {
      key: 'extracting',
      label: 'Extracting information',
      tone: 'info',
      progressPct: job?.progress_pct ?? 55,
      detail: 'Creating organized searchable sections and key facts.',
    };
  }
  if (stage === 'extracting' || job?.status === 'running') {
    return {
      key: 'processing',
      label: 'Processing',
      tone: 'info',
      progressPct: job?.progress_pct ?? 20,
      detail: 'Reading document layout and scanned pages.',
    };
  }
  if (stage === 'scanning') {
    return {
      key: 'scanning',
      label: 'Security scanning',
      tone: 'info',
      progressPct: 10,
      detail: 'Checking file integrity and running antivirus scan.',
    };
  }
  return {
    key: 'uploaded',
    label: 'Uploaded',
    tone: 'neutral',
    progressPct: job?.progress_pct ?? 0,
    detail: 'Saved safely and queued for background processing.',
  };
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatShortDate(value: string): string {
  try {
    return new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  } catch {
    return value;
  }
}

export function formatLocationLabel(item: {
  page_start: number | null;
  page_end?: number | null;
  sheet_name?: string | null;
  row_start?: number | null;
  row_end?: number | null;
  section_path?: string | null;
}): string {
  const parts: string[] = [];
  if (item.page_start !== null && item.page_start !== undefined) {
    parts.push(
      item.page_end && item.page_end !== item.page_start
        ? `Pages ${item.page_start}–${item.page_end}`
        : `Page ${item.page_start}`,
    );
  }
  if (item.sheet_name) {
    parts.push(`Sheet: ${item.sheet_name}`);
  }
  if (item.row_start !== null && item.row_start !== undefined) {
    parts.push(
      item.row_end && item.row_end !== item.row_start
        ? `Rows ${item.row_start}–${item.row_end}`
        : `Row ${item.row_start}`,
    );
  }
  if (item.section_path) {
    parts.push(item.section_path);
  }
  return parts.join(' · ') || 'Document passage';
}

export function getRelevanceLabel(hit: SearchHit): { label: string; tone: 'strong' | 'good' | 'related' } {
  const vec = hit.vector_score ?? 0;
  const kw = hit.keyword_score ?? 0;
  if (kw >= 0.3 || vec >= 0.72 || hit.rrf_score >= 0.025) {
    return { label: 'Strong match', tone: 'strong' };
  }
  if (vec >= 0.55 || kw > 0 || hit.rrf_score >= 0.015) {
    return { label: 'Good match', tone: 'good' };
  }
  return { label: 'Related passage', tone: 'related' };
}

export type HealthLabel = 'Operational' | 'Degraded' | 'Unavailable' | 'Not configured';

export type HealthItemView = {
  id: string;
  label: string;
  status: HealthLabel;
  detail: string;
};

export function deriveSystemHealth(
  readiness: SystemReadiness | null,
  liveOk: boolean,
): { overall: HealthLabel; headline: string; items: HealthItemView[] } {
  if (!liveOk && !readiness) {
    const unavailableItem = (id: string, label: string): HealthItemView => ({
      id,
      label,
      status: 'Unavailable',
      detail: 'Backend API cannot be reached.',
    });
    return {
      overall: 'Unavailable',
      headline: 'Backend Unavailable',
      items: [
        unavailableItem('api', 'Backend API'),
        unavailableItem('db', 'Database'),
        unavailableItem('redis', 'Redis'),
        unavailableItem('workers', 'Document processing workers'),
        unavailableItem('scanner', 'Malware scanner'),
        unavailableItem('embedding', 'AI Indexing Service'),
        unavailableItem('llm', 'AI Answer Assistant'),
        unavailableItem('index', 'Search index'),
      ],
    };
  }

  const c = readiness?.components;
  const ai = c?.ai_provider;
  const rt = ai?.runtime;

  const mapSimple = (raw?: string, configured = true): HealthLabel => {
    if (!configured) return 'Not configured';
    if (raw === 'ok' || raw === 'inline_serverless') return 'Operational';
    if (raw === 'degraded' || raw === 'dev_skip' || raw === 'upload_guard_only') return 'Degraded';
    if (raw === 'skipped_in_test') return 'Not configured';
    if (!raw) return 'Unavailable';
    return 'Unavailable';
  };

  const apiItem: HealthItemView = {
    id: 'api',
    label: 'Backend API',
    status: liveOk ? 'Operational' : 'Unavailable',
    detail: liveOk ? 'Authenticated API gateway responding normally.' : 'Liveness check failed.',
  };

  const dbStatus = mapSimple(c?.database?.status);
  const dbItem: HealthItemView = {
    id: 'db',
    label: 'Database',
    status:
      dbStatus === 'Operational' && c?.database?.dialect === 'postgresql' && c?.database?.pgvector !== true
        ? 'Degraded'
        : dbStatus,
    detail:
      c?.database?.status === 'ok'
        ? `${c.database.dialect || 'Database'} connected${c.database.pgvector === true ? ' (full search ready)' : ''}.`
        : 'Database health check unavailable.',
  };

  const redisItem: HealthItemView = {
    id: 'redis',
    label: 'Redis',
    status: mapSimple(c?.redis?.status),
    detail:
      c?.redis?.status === 'ok'
        ? 'Background job broker and rate-limit cache ready.'
        : c?.redis?.status === 'inline_serverless'
        ? 'Inline serverless mode active (in-process rate guard; no Redis broker needed).'
        : 'Redis connection unavailable.',
  };

  const workerItem: HealthItemView = {
    id: 'workers',
    label: 'Document processing workers',
    status: mapSimple(c?.workers?.status),
    detail:
      c?.workers?.status === 'ok'
        ? `${c.workers.active_workers ?? 1} background worker(s) online.`
        : c?.workers?.status === 'inline_serverless'
        ? 'Inline request-scoped document indexing active.'
        : 'Workers not responding; queued uploads will resume once online.',
  };

  const scannerStatusRaw = c?.malware_scanner?.status;
  const scannerConfigured = scannerStatusRaw !== 'dev_skip' && scannerStatusRaw !== 'upload_guard_only';
  const scannerItem: HealthItemView = {
    id: 'scanner',
    label: 'Malware scanner',
    status: scannerConfigured ? mapSimple(scannerStatusRaw) : 'Degraded',
    detail:
      scannerStatusRaw === 'ok'
        ? 'ClamAV antivirus scanner active on every upload.'
        : scannerStatusRaw === 'upload_guard_only'
        ? 'Serverless magic-byte and size upload guard active (ClamAV disabled).'
        : scannerConfigured
        ? 'Scanner unreachable; new uploads are quarantined automatically.'
        : 'Malware scan bypass enabled in dev configuration.',
  };

  const aiEnabled = ai?.provider && ai.provider !== 'none';
  const embInstalled = rt?.embedding_model_installed;
  const embStatus: HealthLabel = !aiEnabled
    ? 'Not configured'
    : rt?.status === 'ok' && embInstalled
    ? 'Operational'
    : rt?.status === 'degraded' || (rt?.status && embInstalled === false)
    ? 'Degraded'
    : 'Unavailable';

  const externalAiEnabled = Boolean(ai?.external_ai_enabled);
  const embItem: HealthItemView = {
    id: 'embedding',
    label: 'AI Indexing Service',
    status: embStatus,
    detail:
      embStatus === 'Operational'
        ? `${externalAiEnabled ? 'Cloud' : 'Local'} indexing model (${ai?.embedding_model || 'bge-m3'}) ready.`
        : `Indexing model (${ai?.embedding_model || 'bge-m3'}) is ${embStatus.toLowerCase()}.`,
  };

  const chatInstalled = rt?.chat_model_installed;
  const llmStatus: HealthLabel = !aiEnabled
    ? 'Not configured'
    : rt?.status === 'ok' && chatInstalled
    ? 'Operational'
    : rt?.status === 'degraded' || (rt?.status && chatInstalled === false)
    ? 'Degraded'
    : 'Unavailable';

  const llmItem: HealthItemView = {
    id: 'llm',
    label: 'AI Answer Assistant',
    status: llmStatus,
    detail:
      llmStatus === 'Operational'
        ? externalAiEnabled
          ? `Cloud answer assistant (${ai?.chat_model}) ready.`
          : `Local answer assistant (${ai?.chat_model || 'qwen3.5:4b'}) ready (external AI disabled).`
        : `Answer assistant (${ai?.chat_model || 'qwen3.5:4b'}) is ${llmStatus.toLowerCase()}.`,
  };

  const searchEnabled = ai?.rag_enabled !== false;
  const idxStatus: HealthLabel = !searchEnabled ? 'Not configured' : mapSimple(c?.search_index?.status);
  const idxItem: HealthItemView = {
    id: 'index',
    label: 'Search index',
    status: idxStatus,
    detail:
      idxStatus === 'Operational'
        ? `${c?.search_index?.indexed_chunks ?? 0} indexed passages searchable.`
        : 'Search index requires database readiness.',
  };

  const items = [apiItem, dbItem, redisItem, workerItem, scannerItem, embItem, llmItem, idxItem];
  const anyUnavailable = items.some((i) => i.status === 'Unavailable');
  const anyDegraded = items.some((i) => i.status === 'Degraded' || i.status === 'Not configured');

  if (!liveOk) {
    return { overall: 'Unavailable', headline: 'Backend Unavailable', items };
  }
  if (anyUnavailable || anyDegraded) {
    const coreIssue = [dbItem, redisItem, scannerItem, workerItem, embItem, llmItem].find(
      (i) => i.status !== 'Operational',
    );
    return {
      overall: 'Degraded',
      headline: coreIssue ? `System Degraded (${coreIssue.label})` : 'System Degraded',
      items,
    };
  }
  return { overall: 'Operational', headline: 'All Systems Operational', items };
}

export const SEARCH_EXAMPLES = [
  'Find the ABC vendor agreement',
  'Locate invoices above ₹5 lakh',
  'Find documents mentioning cloud infrastructure',
  'Search for the automatic renewal clause',
  'Find the 2025 project proposal',
];

export const SUGGESTED_ASK_QUESTIONS = [
  'Summarize the selected document.',
  'Find important contract deadlines.',
  'Compare two agreements.',
  'Find the latest invoice.',
  'Identify differences between document versions.',
  'Find information about a particular vendor.',
];

export const SEARCH_MODE_META = [
  {
    value: 'hybrid' as const,
    label: 'Hybrid (Recommended)',
    tooltip: 'Hybrid: Searches by meaning and exact words together.',
  },
  {
    value: 'semantic' as const,
    label: 'Semantic (Meaning & Concepts)',
    tooltip: 'Semantic: Finds related ideas even when exact wording differs.',
  },
  {
    value: 'keyword' as const,
    label: 'Keyword (Exact Words & Codes)',
    tooltip: 'Keyword: Matches exact codes, identifiers, and phrases.',
  },
];

export const ONBOARDING_STEPS = [
  {
    step: 1,
    title: 'Upload your document',
    summary:
      'Drag and drop PDFs, Word documents, spreadsheets, text files, or scanned images from Dashboard or My Documents, and choose the right access level.',
    actionLabel: 'Open My Documents',
  },
  {
    step: 2,
    title: 'Wait for security scanning and indexing',
    summary:
      'Every upload automatically passes through antivirus checking, text/OCR reading, and secure search indexing. Watch live status badges update to Indexed.',
    actionLabel: 'Go to Dashboard',
  },
  {
    step: 3,
    title: 'Find your document using Find Documents',
    summary:
      'Search using plain English questions, invoice numbers, vendor names, or policy topics — even when words appear inside scanned pages.',
    actionLabel: 'Open Find Documents',
  },
  {
    step: 4,
    title: 'Ask questions using Ask AI',
    summary:
      'Ask focused questions across one document or your whole accessible library, compare agreements, and ask follow-up questions in persistent threads.',
    actionLabel: 'Open Ask AI',
  },
  {
    step: 5,
    title: 'Open citations to verify answers',
    summary:
      'Click any numbered source card below an AI answer to preview the exact document text, page number, and downloadable original file.',
    actionLabel: 'Finish Tour',
  },
];

export const HELP_ARTICLES = [
  {
    id: 'upload-security',
    title: 'How uploads and security scanning work',
    keywords: 'upload clamav quarantine malware scan pdf docx xlsx images formats size limit',
    body: 'Every uploaded file (up to 20 MB across PDF, DOCX, TXT, CSV, XLSX, PNG, JPG, WEBP, and TIFF) is scanned by ClamAV before any text is extracted or stored in search. Files that fail security verification are held in quarantine and blocked from search and AI answers.',
  },
  {
    id: 'classification-access',
    title: 'Choosing the right classification level',
    keywords: 'classification company internal department confidential restricted access share permission',
    body: 'Company Internal files are readable across your organization. Department files stay within your department. Confidential files are reserved for owners, leads, and explicit grants. Restricted files stay private until you grant access to specific colleagues, groups, or departments.',
  },
  {
    id: 'search-tips',
    title: 'Finding contracts, invoices, and scanned PDFs',
    keywords: 'search hybrid semantic keyword filter invoice clause ocr',
    body: 'Use Find Documents for both everyday questions ("Find the ABC vendor agreement") and exact document codes ("INV-2026-4091"). Open Advanced Search when you want to filter by department, classification, single document, Semantic mode, or Keyword matching.',
  },
  {
    id: 'ask-ai-grounding',
    title: 'Using Ask AI with citations and comparisons',
    keywords: 'ask ai citations grounded discrepancies insufficient evidence compare versions verify',
    body: 'Ask AI answers strictly from company documents you are authorized to access—for example, "What are the payment terms in the vendor contract?" or "Compare termination rules across our two policies." Every answer cites the source file and page number, flags conflicting agreements, and refuses to guess when evidence is missing.',
  },
  {
    id: 'extracted-data-export',
    title: 'Supporting tools: Extracted Data and exports',
    keywords: 'extracted data ocr csv json txt copy export fields',
    body: 'Open Extracted Data as a supporting utility to review automatically detected names, emails, phones, addresses, dates, amounts, and reference IDs, inspect OCR text, and download clean CSV, JSON, or TXT summaries.',
  },
];

export const FAQ_ITEMS = [
  {
    q: 'Why can another employee not see a document I uploaded?',
    a: 'Documents marked Department, Confidential, or Restricted are filtered automatically by organization, department, and explicit access policies before search or AI answers run. Use Manage Access on a document in My Documents to grant specific colleagues or teams read access.',
  },
  {
    q: 'Why does a newly uploaded file say Processing or Extracting information?',
    a: 'Large PDFs and scanned images go through OCR reading and secure indexing in background workers so the interface stays fast. Once the status changes to Indexed, the file becomes searchable in Find Documents and Ask AI.',
  },
  {
    q: 'What is OCR?',
    a: 'OCR (Optical Character Recognition) converts scanned paper PDFs, receipts, and image files into selectable, searchable text automatically during processing.',
  },
  {
    q: 'Why did Ask AI say there is insufficient evidence?',
    a: 'The assistant refuses to guess when a topic does not appear in your accessible indexed documents or when a matching file is still processing or outside your permissions.',
  },
];

export const TROUBLESHOOTING_ITEMS = [
  {
    issue: 'A document stays on Uploaded or Processing',
    resolution:
      'Ask an administrator to check System Health under Administration to verify Document processing workers and AI Indexing Service are Operational, then open the document menu in My Documents and select Reindex Document.',
  },
  {
    issue: 'My upload was placed in Quarantined status',
    resolution:
      'Either antivirus scanning detected an issue or the scanner service was temporarily offline. Quarantined files cannot be searched, opened, or previewed until verified clean.',
  },
  {
    issue: 'Ask AI reports the local AI assistant is unavailable',
    resolution:
      'Local inference runs privately on your host server with external cloud AI disabled. Ensure the Ollama service and local AI models are Operational in System Health.',
  },
];
