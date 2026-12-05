export type ExtractedFields = {
  filename: string;
  emails: string[];
  phone_numbers: string[];
  urls: string[];
  dates: string[];
  currency_values: string[];
  possible_headings: string[];
  identifiers?: string[];
  names?: string[];
  addresses?: string[];
  line_count: number;
  word_count: number;
  preview: string;
  note: string;
};

export type UserPreferences = {
  onboarding_completed?: boolean;
  preferred_search_mode?: SearchMode;
  show_technical_details?: boolean;
  default_classification?: string;
};

export type UserProfile = {
  id: string;
  org_id: string;
  department_id: string | null;
  role: string;
  email: string;
  full_name: string;
  is_active: boolean;
  organization_name?: string | null;
  organization_slug?: string | null;
  department_name?: string | null;
  department_code?: string | null;
  preferences?: UserPreferences;
};

export type DocumentVersionSummary = {
  id: string;
  version_number: number;
  original_filename: string;
  detected_mime: string;
  file_ext: string;
  size_bytes: number;
  sha256_hash: string;
  malware_scan_status: string;
  processing_status: string;
  extraction_method: string | null;
  page_count: number | null;
  text_char_count: number;
  created_at: string;
};

export type IngestionJobSummary = {
  id: string;
  status: string;
  current_stage: string;
  progress_pct: number;
  error_category: string | null;
  error_detail: string | null;
  updated_at: string;
};

export type DocumentRecord = {
  id: string;
  org_id: string;
  department_id: string | null;
  owner_id: string;
  title: string;
  original_filename: string;
  category?: string | null;
  owner_name?: string | null;
  department_name?: string | null;
  department_code?: string | null;
  classification_level: string;
  status: string;
  legal_hold: boolean;
  created_at: string;
  updated_at: string;
  current_version: DocumentVersionSummary | null;
  latest_ingestion_job?: IngestionJobSummary | null;
  text?: string | null;
  truncated?: boolean;
  fields?: ExtractedFields | null;
};

export type DocumentStats = {
  total_accessible: number;
  indexed_count: number;
  processing_count: number;
  failed_count: number;
  quarantined_count: number;
  can_view_quarantined: boolean;
};

export type DocumentListParams = {
  limit?: number;
  offset?: number;
  search?: string;
  status_filter?: string;
  department_id?: string;
  category?: string;
  classification_level?: string;
  file_ext?: string;
  processing_status?: string;
  date_from?: string;
  date_to?: string;
  sort_by?: 'updated_at' | 'created_at' | 'original_filename' | 'classification_level';
  sort_dir?: 'asc' | 'desc';
};

export type DocumentPolicyRecord = {
  id: string;
  document_id: string;
  principal_type: 'user' | 'department' | 'group' | 'role' | 'org';
  principal_id: string;
  permission: 'read' | 'write' | 'manage' | 'delete';
  granted_by: string;
  created_at: string;
};

export type SharePrincipals = {
  users: { id: string; full_name: string; email: string; department_id: string | null }[];
  departments: { id: string; name: string; code: string }[];
  groups: { id: string; name: string; department_id: string | null }[];
};

export type SystemReadiness = {
  status: string;
  environment?: string;
  components?: {
    database?: { status?: string; dialect?: string; pgvector?: boolean | string; detail?: string };
    storage?: { status?: string; backend?: string; detail?: string };
    redis?: { status?: string; detail?: string };
    workers?: { status?: string; active_workers?: number; detail?: string };
    malware_scanner?: { status?: string; engine?: string; policy?: string; detail?: string };
    search_index?: {
      status?: string;
      rag_enabled?: boolean;
      indexed_chunks?: number;
      indexed_vectors?: number;
      vector_index?: string;
      fts_index?: string;
      detail?: string;
    };
    ai_provider?: {
      provider?: string;
      embedding_model?: string;
      embedding_dimensions?: number;
      chat_model?: string;
      external_ai_enabled?: boolean;
      rag_enabled?: boolean;
      runtime?: {
        status?: string;
        embedding_model?: string;
        embedding_model_installed?: boolean;
        chat_model?: string;
        chat_model_installed?: boolean;
        installed_models?: string[];
        detail?: string;
      };
      reranker?: { active?: boolean; provider?: string; reason?: string };
    };
  };
};

export type DepartmentRecord = {
  id: string;
  org_id: string;
  name: string;
  code: string;
  created_at: string;
};

export type GroupRecord = {
  id: string;
  org_id: string;
  department_id: string | null;
  name: string;
  created_at: string;
};

export type AuditLogRecord = {
  id: string;
  org_id: string | null;
  actor_user_id: string | null;
  event_type: string;
  resource_type: string;
  resource_id: string | null;
  outcome: string;
  ip_address: string | null;
  request_id: string | null;
  details_json: Record<string, unknown>;
  created_at: string;
};

export type AdminOverview = {
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  retention_days: number;
  users_count: number;
  departments_count: number;
  groups_count: number;
  documents_count: number;
  indexed_jobs: number;
  active_jobs: number;
  failed_jobs: number;
  quarantined_documents: number;
  roles: { id: string; name: string; description: string; permissions: string[] }[];
  classification_rules: { level: string; label: string; summary: string; access_rule: string }[];
};

export type AdminIngestionJob = {
  id: string;
  document_id: string;
  document_title: string;
  filename: string;
  version_number: number;
  status: string;
  current_stage: string;
  progress_pct: number;
  attempt_count: number;
  error_category: string | null;
  error_detail: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type SearchHistoryItem = {
  id: string;
  query_text: string;
  search_mode: string;
  result_count: number;
  latency_ms: number;
  created_at: string;
};

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const runtimeHost = typeof window !== 'undefined' ? window.location.hostname : 'localhost';
const isLoopbackHost =
  runtimeHost === 'localhost' || runtimeHost === '127.0.0.1' || runtimeHost === '::1';

const defaultApiBase = isLoopbackHost
  ? runtimeHost === '127.0.0.1'
    ? 'http://127.0.0.1:8000'
    : 'http://localhost:8000'
  : '';

export const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? defaultApiBase).replace(/\/$/, '');

let memoryCsrfToken: string | null = null;
let onUnauthorizedCallback: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  memoryCsrfToken = token;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorizedCallback = handler;
}

export function readCsrfToken(): string | null {
  if (typeof document !== 'undefined') {
    const match = document.cookie.match(/(?:^|;\s*)de_csrf=([^;]+)/);
    if (match) return decodeURIComponent(match[1]);
  }
  return memoryCsrfToken;
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || 'GET').toUpperCase();
  const headers = new Headers(init.headers);
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    const csrf = readCsrfToken();
    if (csrf) {
      headers.set('X-CSRF-Token', csrf);
    }
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: 'include',
  });

    if (!response.ok) {
      let code = `http_${response.status}`;
      let message =
        API_BASE === '' && (response.status === 404 || response.status === 405)
          ? 'Backend API is not connected to this hosted frontend. Configure VITE_API_BASE_URL for a hosted backend, or use the local stack at http://127.0.0.1:5173/.'
          : `Request failed (${response.status}).`;
      try {
        const payload = await response.json();
        if (payload?.error?.code) code = String(payload.error.code);
        if (payload?.error?.message) message = String(payload.error.message);
        else if (typeof payload?.detail === 'string') message = payload.detail;
      } catch {
        // Ignore non-JSON error body
      }
      if (response.status === 401 && path !== '/api/v1/auth/login' && path !== '/api/v1/auth/me') {
        onUnauthorizedCallback?.();
      }
      throw new ApiError(response.status, code, message);
    }

  return (await response.json()) as T;
}

export async function fetchHealthLive(): Promise<{
  ok: boolean;
  instantWorkspaceEnabled: boolean;
}> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/health/live`, { credentials: 'include' });
    if (!res.ok) return { ok: false, instantWorkspaceEnabled: true };
    const ct = res.headers.get('content-type') || '';
    if (!ct.toLowerCase().includes('application/json')) return { ok: false, instantWorkspaceEnabled: true };
    const data = (await res.json()) as { status?: string; instant_workspace_enabled?: boolean };
    return {
      ok: data?.status === 'ok',
      instantWorkspaceEnabled: data?.instant_workspace_enabled !== false,
    };
  } catch {
    return { ok: false, instantWorkspaceEnabled: true };
  }
}

export async function checkApiHealth(): Promise<boolean> {
  const res = await fetchHealthLive();
  return res.ok;
}

export async function fetchSystemReadiness(): Promise<SystemReadiness | null> {
  try {
    const res = await fetch(`${API_BASE}/api/v1/health/ready`, { credentials: 'include' });
    if (!res.ok) return null;
    return (await res.json()) as SystemReadiness;
  } catch {
    return null;
  }
}

export async function fetchCurrentUser(): Promise<UserProfile> {
  return apiRequest<UserProfile>('/api/v1/auth/me');
}

export async function updateUserPreferences(
  updates: UserPreferences,
): Promise<{ preferences: UserPreferences }> {
  return apiRequest<{ preferences: UserPreferences }>('/api/v1/auth/preferences', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(updates),
  });
}

export async function loginWithPassword(
  email: string,
  password: string,
): Promise<{ user: UserProfile; csrf_token: string }> {
  const res = await apiRequest<{ user: UserProfile; csrf_token: string }>('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
  setCsrfToken(res.csrf_token);
  return res;
}

export async function enterRandomWorkspace(): Promise<{ user: UserProfile; csrf_token: string }> {
  const res = await apiRequest<{ user: UserProfile; csrf_token: string }>('/api/v1/auth/workspace-access', {
    method: 'POST',
  });
  setCsrfToken(res.csrf_token);
  return res;
}

export async function logoutSession(): Promise<void> {
  try {
    await apiRequest<{ message: string }>('/api/v1/auth/logout', { method: 'POST' });
  } finally {
    setCsrfToken(null);
  }
}

export async function listAccessibleDocuments(
  params: DocumentListParams = {},
): Promise<{ items: DocumentRecord[]; total: number; limit?: number; offset?: number }> {
  const qs = new URLSearchParams();
  qs.set('limit', String(params.limit ?? 50));
  if (params.offset !== undefined && params.offset > 0) qs.set('offset', String(params.offset));
  if (params.search?.trim()) qs.set('search', params.search.trim());
  if (params.status_filter) qs.set('status_filter', params.status_filter);
  if (params.department_id) qs.set('department_id', params.department_id);
  if (params.category?.trim()) qs.set('category', params.category.trim());
  if (params.classification_level) qs.set('classification_level', params.classification_level);
  if (params.file_ext) qs.set('file_ext', params.file_ext);
  if (params.processing_status) qs.set('processing_status', params.processing_status);
  if (params.date_from) qs.set('date_from', params.date_from);
  if (params.date_to) qs.set('date_to', params.date_to);
  if (params.sort_by) qs.set('sort_by', params.sort_by);
  if (params.sort_dir) qs.set('sort_dir', params.sort_dir);
  return apiRequest<{ items: DocumentRecord[]; total: number; limit?: number; offset?: number }>(
    `/api/v1/documents?${qs.toString()}`,
  );
}

export async function fetchDocumentStats(): Promise<DocumentStats> {
  return apiRequest<DocumentStats>('/api/v1/documents/stats');
}

export async function fetchDocumentDetail(docId: string): Promise<DocumentRecord> {
  return apiRequest<DocumentRecord>(`/api/v1/documents/${encodeURIComponent(docId)}`);
}

export async function uploadEnterpriseDocument(
  file: File,
  classificationLevel = 'department',
  options: { departmentId?: string; category?: string; title?: string } = {},
): Promise<DocumentRecord> {
  const body = new FormData();
  body.append('file', file);
  body.append('classification_level', classificationLevel);
  if (options.departmentId) body.append('department_id', options.departmentId);
  if (options.category?.trim()) body.append('category', options.category.trim());
  if (options.title?.trim()) body.append('title', options.title.trim());
  return apiRequest<DocumentRecord>('/api/v1/documents', {
    method: 'POST',
    body,
  });
}

export async function fetchDocumentVersions(docId: string): Promise<DocumentVersionSummary[]> {
  return apiRequest<DocumentVersionSummary[]>(`/api/v1/documents/${encodeURIComponent(docId)}/versions`);
}

export async function uploadDocumentVersion(docId: string, file: File): Promise<DocumentRecord> {
  const body = new FormData();
  body.append('file', file);
  return apiRequest<DocumentRecord>(`/api/v1/documents/${encodeURIComponent(docId)}/versions`, {
    method: 'POST',
    body,
  });
}

export async function listDocumentPolicies(docId: string): Promise<DocumentPolicyRecord[]> {
  return apiRequest<DocumentPolicyRecord[]>(`/api/v1/documents/${encodeURIComponent(docId)}/policies`);
}

export async function grantDocumentPolicy(
  docId: string,
  payload: { principal_type: 'user' | 'department' | 'group' | 'role' | 'org'; principal_id: string; permission: 'read' | 'write' | 'manage' | 'delete' },
): Promise<DocumentPolicyRecord> {
  return apiRequest<DocumentPolicyRecord>(`/api/v1/documents/${encodeURIComponent(docId)}/policies`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function revokeDocumentPolicy(docId: string, policyId: string): Promise<void> {
  await apiRequest<{ message: string }>(
    `/api/v1/documents/${encodeURIComponent(docId)}/policies/${encodeURIComponent(policyId)}`,
    { method: 'DELETE' },
  );
}

export async function listSharePrincipals(): Promise<SharePrincipals> {
  return apiRequest<SharePrincipals>('/api/v1/documents/principals');
}

export async function listDepartments(): Promise<DepartmentRecord[]> {
  return apiRequest<DepartmentRecord[]>('/api/v1/admin/departments');
}

export async function deleteEnterpriseDocument(docId: string): Promise<void> {
  await apiRequest<{ message: string }>(`/api/v1/documents/${encodeURIComponent(docId)}`, {
    method: 'DELETE',
  });
}

export function getDocumentDownloadUrl(docId: string): string {
  return `${API_BASE}/api/v1/documents/${encodeURIComponent(docId)}/download`;
}

export type SearchMode = 'hybrid' | 'semantic' | 'keyword';

export type RetrievalFilters = {
  document_ids?: string[];
  department_id?: string | null;
  category?: string | null;
  classification_level?: string | null;
  element_type?: string | null;
};

export type SearchHit = {
  chunk_id: string;
  document_id: string;
  document_version_id: string;
  document_title: string;
  filename: string;
  version_number: number;
  classification_level: string;
  category: string | null;
  department_id: string | null;
  chunk_index: number;
  snippet: string;
  page_start: number | null;
  page_end: number | null;
  section_path: string | null;
  sheet_name: string | null;
  row_start: number | null;
  row_end: number | null;
  element_type: string;
  vector_score: number | null;
  keyword_score: number | null;
  rrf_score: number;
  rerank_score: number | null;
  document_url: string;
  download_url: string;
};

export type SearchResponse = {
  query: string;
  mode: SearchMode;
  results: SearchHit[];
  total: number;
  embedding_latency_ms: number;
  retrieval_latency_ms: number;
  rerank_latency_ms: number;
  reranker_active: boolean;
  reranker_provider: string;
  reranker_reason: string | null;
  semantic_candidate_count: number;
  keyword_candidate_count: number;
};

export type RagCitation = {
  chunk_id: string | null;
  document_id: string | null;
  document_version_id: string | null;
  filename: string;
  document_title: string;
  version_number: number | null;
  page_start: number | null;
  page_end: number | null;
  section_path: string | null;
  sheet_name: string | null;
  row_start: number | null;
  row_end: number | null;
  snippet: string;
  document_url: string | null;
  download_url: string | null;
  accessible: boolean;
};

export type ChatResponse = {
  conversation_id: string;
  message_id: string;
  answer: string;
  grounded: boolean;
  confidence: string;
  conflicts_detected: string[];
  citations: RagCitation[];
  retrieval_metadata: Record<string, unknown>;
  model_used: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  latency_ms: number;
};

export type ConversationSummary = {
  id: string;
  title: string;
  scope_document_ids: string[] | null;
  created_at: string;
  updated_at: string;
};

export type ChatMessageRecord = {
  id: string;
  role: 'user' | 'assistant' | string;
  content: string;
  citations: RagCitation[];
  retrieval_metadata: Record<string, unknown>;
  model_used: string | null;
  latency_ms: number | null;
  created_at: string;
};

export type ConversationDetail = ConversationSummary & {
  messages: ChatMessageRecord[];
};

export type IngestionJobDetail = {
  id: string;
  document_version_id: string;
  celery_task_id: string | null;
  status: string;
  current_stage: string;
  progress_pct: number;
  attempt_count: number;
  max_attempts: number;
  error_category: string | null;
  error_detail: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
};

export async function searchDocuments(payload: {
  query: string;
  mode: SearchMode;
  top_k?: number;
  filters?: RetrievalFilters;
}): Promise<SearchResponse> {
  return apiRequest<SearchResponse>('/api/v1/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fetchSearchHistory(): Promise<SearchHistoryItem[]> {
  return apiRequest<SearchHistoryItem[]>('/api/v1/search/history');
}

export async function askRagChat(payload: {
  question: string;
  conversation_id?: string | null;
  mode?: SearchMode;
  filters?: RetrievalFilters;
}): Promise<ChatResponse> {
  return apiRequest<ChatResponse>('/api/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function listConversations(): Promise<ConversationSummary[]> {
  return apiRequest<ConversationSummary[]>('/api/v1/conversations');
}

export async function createConversation(payload: {
  title?: string;
  scope_document_ids?: string[];
}): Promise<ConversationSummary> {
  return apiRequest<ConversationSummary>('/api/v1/conversations', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fetchConversation(conversationId: string): Promise<ConversationDetail> {
  return apiRequest<ConversationDetail>(`/api/v1/conversations/${encodeURIComponent(conversationId)}`);
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await apiRequest<{ message: string }>(`/api/v1/conversations/${encodeURIComponent(conversationId)}`, {
    method: 'DELETE',
  });
}

export async function reindexDocument(docId: string): Promise<IngestionJobDetail> {
  return apiRequest<IngestionJobDetail>(`/api/v1/documents/${encodeURIComponent(docId)}/reindex`, {
    method: 'POST',
  });
}

export async function fetchIngestionJob(jobId: string): Promise<IngestionJobDetail> {
  return apiRequest<IngestionJobDetail>(`/api/v1/ingestion/${encodeURIComponent(jobId)}`);
}

export async function fetchAdminOverview(): Promise<AdminOverview> {
  return apiRequest<AdminOverview>('/api/v1/admin/overview');
}

export async function fetchAdminUsers(): Promise<UserProfile[]> {
  return apiRequest<UserProfile[]>('/api/v1/admin/users');
}

export async function createAdminUser(payload: {
  email: string;
  full_name: string;
  password: string;
  role_name: string;
  department_id?: string | null;
}): Promise<UserProfile> {
  return apiRequest<UserProfile>('/api/v1/admin/users', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function createAdminDepartment(payload: { name: string; code: string }): Promise<DepartmentRecord> {
  return apiRequest<DepartmentRecord>('/api/v1/admin/departments', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function fetchAdminGroups(): Promise<GroupRecord[]> {
  return apiRequest<GroupRecord[]>('/api/v1/admin/groups');
}

export async function createAdminGroup(payload: {
  name: string;
  department_id?: string | null;
}): Promise<GroupRecord> {
  return apiRequest<GroupRecord>('/api/v1/admin/groups', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function addAdminGroupMember(groupId: string, userId: string): Promise<{ message: string }> {
  return apiRequest<{ message: string }>(
    `/api/v1/admin/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(userId)}`,
    { method: 'POST' },
  );
}

export async function fetchAdminJobs(limit = 50): Promise<AdminIngestionJob[]> {
  return apiRequest<AdminIngestionJob[]>(`/api/v1/admin/jobs?limit=${limit}`);
}

export async function fetchAdminAuditLogs(limit = 100): Promise<AuditLogRecord[]> {
  return apiRequest<AuditLogRecord[]>(`/api/v1/admin/audit-logs?limit=${limit}`);
}
