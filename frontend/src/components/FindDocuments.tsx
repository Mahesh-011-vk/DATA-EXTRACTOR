import { FormEvent, useEffect, useId, useState } from 'react';
import {
  ChevronDown,
  Clock3,
  Download,
  ExternalLink,
  FileSearch,
  LoaderCircle,
  Search,
} from 'lucide-react';
import {
  ApiError,
  DepartmentRecord,
  DocumentRecord,
  SearchHistoryItem,
  SearchHit,
  SearchMode,
  SearchResponse,
  UserProfile,
  fetchSearchHistory,
  getDocumentDownloadUrl,
  searchDocuments,
} from '../api/client';
import {
  CLASSIFICATION_OPTIONS,
  SEARCH_EXAMPLES,
  SEARCH_MODE_META,
  formatLocationLabel,
  getRelevanceLabel,
  isAdminRole,
} from '../constants/productCopy';
import { WhatIsThisHelp } from './EnterpriseUi';

export function FindDocuments({
  user,
  documents,
  departments,
  onPreviewDocument,
}: {
  user: UserProfile;
  documents: DocumentRecord[];
  departments: DepartmentRecord[];
  onPreviewDocument: (docId: string) => Promise<void>;
}) {
  const inputId = useId();
  const modeId = useId();
  const clsId = useId();
  const deptId = useId();
  const scopeId = useId();

  const [query, setQuery] = useState('');
  const [mode, setMode] = useState<SearchMode>('hybrid');
  const [classificationFilter, setClassificationFilter] = useState('');
  const [departmentFilter, setDepartmentFilter] = useState('');
  const [scopeDocId, setScopeDocId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [history, setHistory] = useState<SearchHistoryItem[]>([]);
  const [showDiagnostics, setShowDiagnostics] = useState(false);

  const activeDocs = documents.filter((d) => d.status === 'active');
  const canSeeDiagnostics = isAdminRole(user.role);

  useEffect(() => {
    void (async () => {
      try {
        const items = await fetchSearchHistory();
        setHistory(items);
      } catch {
        // Optional history load
      }
    })();
  }, []);

  const executeSearch = async (targetQuery: string) => {
    const cleaned = targetQuery.trim();
    if (!cleaned) {
      setError('Enter keywords, a document code, or describe what you are looking for.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const res = await searchDocuments({
        query: cleaned,
        mode,
        top_k: 12,
        filters: {
          classification_level: classificationFilter || undefined,
          department_id: departmentFilter || undefined,
          document_ids: scopeDocId ? [scopeDocId] : undefined,
        },
      });
      setResponse(res);
      try {
        const h = await fetchSearchHistory();
        setHistory(h);
      } catch {
        // Ignore history refresh failure
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to search documents right now.');
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void executeSearch(query);
  };

  const selectedModeInfo = SEARCH_MODE_META.find((m) => m.value === mode) || SEARCH_MODE_META[0];

  return (
    <div className="workspace-stack">
      <section className="dedicated-white-panel" aria-labelledby="find-docs-heading">
        <div className="dedicated-view-header">
          <div>
            <h2 id="find-docs-heading">Find Documents</h2>
            <p className="rag-subtitle">
              Search across contracts, policies, invoices, spreadsheets, and scanned files you have permission to open.
            </p>
          </div>
          <WhatIsThisHelp
            title="How Find Documents works"
            summary="Search looks inside document contents, scanned pages, and spreadsheets—not just file names. By default it combines meaning-based matching and exact word matching."
          />
        </div>

        <form className="rag-search-form" onSubmit={handleSubmit}>
          <search className="rag-search-bar-row">
            <label htmlFor={inputId} className="sr-only">
              Search company documents
            </label>
            <div className="rag-input-with-icon search-hero-input">
              <Search size={18} aria-hidden="true" />
              <input
                id={inputId}
                type="search"
                className="rag-text-input"
                placeholder="Search for a contract, invoice, employee policy or any information..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>
            <button type="submit" className="action-capsule-black search-hero-btn" disabled={busy}>
              {busy ? <LoaderCircle size={15} className="spin" aria-hidden="true" /> : <FileSearch size={15} aria-hidden="true" />}
              <span>{busy ? 'Searching…' : 'Search'}</span>
            </button>
          </search>

          <details className="advanced-search-box">
            <summary className="advanced-search-summary">
              <span>Advanced Search &amp; Filters</span>
              <ChevronDown size={14} aria-hidden="true" />
            </summary>
            <div className="advanced-search-content">
              <div className="advanced-filters-grid">
                <div className="form-field-compact">
                  <div className="label-with-tip">
                    <label htmlFor={modeId}>Search Behavior</label>
                    <WhatIsThisHelp
                      label="Explain"
                      title="Search modes"
                      summary={SEARCH_MODE_META.map((m) => m.tooltip).join(' ')}
                    />
                  </div>
                  <select
                    id={modeId}
                    className="ent-select"
                    value={mode}
                    onChange={(e) => setMode(e.target.value as SearchMode)}
                  >
                    {SEARCH_MODE_META.map((m) => (
                      <option key={m.value} value={m.value} title={m.tooltip}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                  <small className="field-helper">{selectedModeInfo.tooltip}</small>
                </div>

                <div className="form-field-compact">
                  <label htmlFor={clsId}>Classification</label>
                  <select
                    id={clsId}
                    className="ent-select"
                    value={classificationFilter}
                    onChange={(e) => setClassificationFilter(e.target.value)}
                  >
                    <option value="">All accessible levels</option>
                    {CLASSIFICATION_OPTIONS.map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="form-field-compact">
                  <label htmlFor={deptId}>Department</label>
                  <select
                    id={deptId}
                    className="ent-select"
                    value={departmentFilter}
                    onChange={(e) => setDepartmentFilter(e.target.value)}
                  >
                    <option value="">All departments</option>
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="form-field-compact">
                  <label htmlFor={scopeId}>Specific Document</label>
                  <select
                    id={scopeId}
                    className="ent-select"
                    value={scopeDocId}
                    onChange={(e) => setScopeDocId(e.target.value)}
                  >
                    <option value="">All active documents ({activeDocs.length})</option>
                    {activeDocs.map((doc) => (
                      <option key={doc.id} value={doc.id}>
                        {doc.original_filename}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {canSeeDiagnostics && (
                <label className="adv-diag-toggle">
                  <input
                    type="checkbox"
                    checked={showDiagnostics}
                    onChange={(e) => setShowDiagnostics(e.target.checked)}
                  />
                  <span>Show retrieval diagnostics (Admin)</span>
                </label>
              )}
            </div>
          </details>
        </form>

        {!response && (
          <div className="examples-and-history">
            <div>
              <span className="chips-heading">Try searching for:</span>
              <div className="suggestion-chips-wrap">
                {SEARCH_EXAMPLES.map((example) => (
                  <button
                    key={example}
                    type="button"
                    className="suggestion-chip"
                    onClick={() => {
                      setQuery(example);
                      void executeSearch(example);
                    }}
                  >
                    {example}
                  </button>
                ))}
              </div>
            </div>

            {history.length > 0 && (
              <div>
                <span className="chips-heading">
                  <Clock3 size={12} aria-hidden="true" /> Your recent searches:
                </span>
                <div className="suggestion-chips-wrap">
                  {history.slice(0, 6).map((h) => (
                    <button
                      key={h.id}
                      type="button"
                      className="suggestion-chip subtle"
                      onClick={() => {
                        setQuery(h.query_text);
                        void executeSearch(h.query_text);
                      }}
                    >
                      {h.query_text}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
          </div>
        )}

        {response && (
          <div className="rag-results-area" aria-live="polite">
            <div className="results-summary-bar">
              <span>
                Found <strong>{response.total}</strong> matching passage{response.total === 1 ? '' : 's'} for “{response.query}”
              </span>
            </div>

            {canSeeDiagnostics && showDiagnostics && (
              <div className="rag-telemetry-bar">
                <span>Mode: {response.mode}</span>
                <span>Retrieval: {response.retrieval_latency_ms} ms</span>
                <span>Query Analysis: {response.embedding_latency_ms} ms</span>
                <span>
                  Candidate pool: {response.semantic_candidate_count}/{response.keyword_candidate_count}
                </span>
                <span>
                  Reranker: {response.reranker_active ? response.reranker_provider : `Hybrid Rank (${response.reranker_reason || 'off'})`}
                </span>
              </div>
            )}

            {response.results.length === 0 ? (
              <div className="rag-empty-state">
                <h3>No matching passages found</h3>
                <p>
                  No indexed passages matched <strong>{response.query}</strong> within your current access permissions or filters.
                </p>
              </div>
            ) : (
              <ul className="rag-hit-list" role="list">
                {response.results.map((hit: SearchHit) => {
                  const rel = getRelevanceLabel(hit);
                  return (
                    <li key={hit.chunk_id} className="rag-hit-card">
                      <div className="rag-hit-header">
                        <div>
                          <strong className="rag-hit-title">{hit.document_title || hit.filename}</strong>
                          <span className="rag-hit-meta">
                            {hit.filename} · Version {hit.version_number} · {formatLocationLabel(hit)}
                            {hit.category ? ` · ${hit.category}` : ''}
                          </span>
                        </div>
                        <div className="rag-score-pills">
                          <span className={`relevance-badge tone-${rel.tone}`}>{rel.label}</span>
                          {canSeeDiagnostics && showDiagnostics && (
                            <>
                              <span className="rag-score-pill">Score {hit.rrf_score.toFixed(3)}</span>
                              {hit.vector_score !== null && (
                                <span className="rag-score-pill">Meaning {hit.vector_score.toFixed(3)}</span>
                              )}
                              {hit.keyword_score !== null && (
                                <span className="rag-score-pill">Keyword {hit.keyword_score.toFixed(3)}</span>
                              )}
                            </>
                          )}
                        </div>
                      </div>
                      <p className="rag-hit-snippet">{hit.snippet}</p>
                      <div className="rag-hit-actions">
                        <button
                          type="button"
                          className="dedicated-pill-btn primary"
                          onClick={() => onPreviewDocument(hit.document_id)}
                        >
                          <ExternalLink size={12} aria-hidden="true" /> Open Document
                        </button>
                        <a
                          className="dedicated-pill-btn"
                          href={getDocumentDownloadUrl(hit.document_id)}
                          style={{ textDecoration: 'none' }}
                        >
                          <Download size={12} aria-hidden="true" /> Download Original
                        </a>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
