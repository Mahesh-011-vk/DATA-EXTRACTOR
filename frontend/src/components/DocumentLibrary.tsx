import { ChangeEvent, FormEvent, useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  Eye,
  FileSpreadsheet,
  History,
  LoaderCircle,
  MoreHorizontal,
  Plus,
  RotateCw,
  Search,
  Trash2,
  UploadCloud,
  Users,
} from 'lucide-react';
import {
  ApiError,
  DepartmentRecord,
  DocumentListParams,
  DocumentPolicyRecord,
  DocumentRecord,
  DocumentVersionSummary,
  SharePrincipals,
  UserProfile,
  deleteEnterpriseDocument,
  fetchDocumentVersions,
  getDocumentDownloadUrl,
  grantDocumentPolicy,
  listAccessibleDocuments,
  listDocumentPolicies,
  listSharePrincipals,
  reindexDocument,
  revokeDocumentPolicy,
  uploadDocumentVersion,
} from '../api/client';
import {
  CLASSIFICATION_OPTIONS,
  formatBytes,
  formatShortDate,
} from '../constants/productCopy';
import {
  ClassificationBadge,
  DocumentStatusPill,
  EnterpriseDialog,
  WhatIsThisHelp,
} from './EnterpriseUi';

type SortCol = 'updated_at' | 'created_at' | 'original_filename' | 'classification_level';

export function DocumentLibrary({
  user,
  departments,
  refreshSignal,
  onOpenUpload,
  onPreviewDocument,
  onOpenExtractedData,
  onDocumentsMutated,
}: {
  user: UserProfile;
  departments: DepartmentRecord[];
  refreshSignal: number;
  onOpenUpload: () => void;
  onPreviewDocument: (docId: string) => Promise<void>;
  onOpenExtractedData: (doc: DocumentRecord) => void;
  onDocumentsMutated: () => Promise<void> | void;
}) {
  const searchId = useId();
  const deptFilterId = useId();
  const clsFilterId = useId();
  const catFilterId = useId();
  const typeFilterId = useId();
  const statusFilterId = useId();
  const fromDateId = useId();
  const toDateId = useId();

  const [items, setItems] = useState<DocumentRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [statusMessage, setStatusMessage] = useState('');

  // Query & filter controls
  const [search, setSearch] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [departmentId, setDepartmentId] = useState('');
  const [category, setCategory] = useState('');
  const [classification, setClassification] = useState('');
  const [fileExt, setFileExt] = useState('');
  const [processingStatus, setProcessingStatus] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sortBy, setSortBy] = useState<SortCol>('updated_at');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(0);
  const pageSize = 15;

  // Row action states & modals
  const [openMenuDocId, setOpenMenuDocId] = useState<string | null>(null);
  const menuContainerRef = useRef<HTMLDivElement>(null);
  const [reindexingId, setReindexingId] = useState<string | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<DocumentRecord | null>(null);
  const [deleting, setDeleting] = useState(false);

  const [versionsDoc, setVersionsDoc] = useState<DocumentRecord | null>(null);
  const [versions, setVersions] = useState<DocumentVersionSummary[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [uploadingVersion, setUploadingVersion] = useState(false);

  const [accessDoc, setAccessDoc] = useState<DocumentRecord | null>(null);
  const [policies, setPolicies] = useState<DocumentPolicyRecord[]>([]);
  const [principals, setPrincipals] = useState<SharePrincipals | null>(null);
  const [accessLoading, setAccessLoading] = useState(false);
  const [principalType, setPrincipalType] = useState<'user' | 'department' | 'group' | 'org'>('user');
  const [principalId, setPrincipalId] = useState('');
  const [permissionLevel, setPermissionLevel] = useState<'read' | 'write' | 'manage' | 'delete'>('read');

  const isAuditor = user.role === 'read_only_auditor';
  const canModifyDoc = (doc: DocumentRecord) =>
    !isAuditor &&
    (user.role === 'system_admin' ||
      doc.owner_id === user.id ||
      (user.role === 'department_admin' && doc.department_id === user.department_id && doc.classification_level !== 'restricted'));

  const loadLibrary = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const params: DocumentListParams = {
        limit: pageSize,
        offset: page * pageSize,
        search: appliedSearch || undefined,
        department_id: departmentId || undefined,
        category: category || undefined,
        classification_level: classification || undefined,
        file_ext: fileExt || undefined,
        processing_status: processingStatus || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        sort_by: sortBy,
        sort_dir: sortDir,
      };
      const res = await listAccessibleDocuments(params);
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load documents.');
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, appliedSearch, departmentId, category, classification, fileExt, processingStatus, dateFrom, dateTo, sortBy, sortDir]);

  useEffect(() => {
    void loadLibrary();
  }, [loadLibrary, refreshSignal]);

  useEffect(() => {
    if (!openMenuDocId) return;
    const onPointerDown = (e: MouseEvent) => {
      if (menuContainerRef.current && !menuContainerRef.current.contains(e.target as Node)) {
        setOpenMenuDocId(null);
      }
    };
    const onKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') setOpenMenuDocId(null);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [openMenuDocId]);

  // Poll automatically while any visible row is actively processing
  useEffect(() => {
    const anyPending = items.some((doc) => {
      const st = doc.latest_ingestion_job?.status || doc.current_version?.processing_status;
      return doc.status === 'active' && st && !['indexed', 'failed', 'quarantined'].includes(st);
    });
    if (!anyPending) return;
    const id = window.setInterval(() => {
      void loadLibrary();
    }, 2500);
    return () => window.clearInterval(id);
  }, [items, loadLibrary]);

  const toggleSort = (col: SortCol) => {
    if (sortBy === col) {
      const nextDir = sortDir === 'asc' ? 'desc' : 'asc';
      setSortDir(nextDir);
      setStatusMessage(`Sorted by ${col.replace('_', ' ')} (${nextDir})`);
    } else {
      setSortBy(col);
      setSortDir(col === 'original_filename' ? 'asc' : 'desc');
      setStatusMessage(`Sorted by ${col.replace('_', ' ')}`);
    }
    setPage(0);
  };

  const submitSearch = (e: FormEvent) => {
    e.preventDefault();
    setPage(0);
    setAppliedSearch(search);
  };

  const resetFilters = () => {
    setSearch('');
    setAppliedSearch('');
    setDepartmentId('');
    setCategory('');
    setClassification('');
    setFileExt('');
    setProcessingStatus('');
    setDateFrom('');
    setDateTo('');
    setPage(0);
  };

  const handleReindex = async (doc: DocumentRecord) => {
    setReindexingId(doc.id);
    setError('');
    try {
      await reindexDocument(doc.id);
      setStatusMessage(`Reindexing queued for ${doc.original_filename}.`);
      await loadLibrary();
      await onDocumentsMutated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not start reindexing.');
    } finally {
      setReindexingId(null);
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setError('');
    try {
      await deleteEnterpriseDocument(deleteTarget.id);
      setStatusMessage(`${deleteTarget.original_filename} was permanently deleted.`);
      setDeleteTarget(null);
      await loadLibrary();
      await onDocumentsMutated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not delete document.');
    } finally {
      setDeleting(false);
    }
  };

  const openVersionsModal = async (doc: DocumentRecord) => {
    setVersionsDoc(doc);
    setVersionsLoading(true);
    setError('');
    try {
      const list = await fetchDocumentVersions(doc.id);
      setVersions(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load version history.');
    } finally {
      setVersionsLoading(false);
    }
  };

  const handleUploadNewVersion = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !versionsDoc) return;
    setUploadingVersion(true);
    setError('');
    try {
      await uploadDocumentVersion(versionsDoc.id, file);
      const updated = await fetchDocumentVersions(versionsDoc.id);
      setVersions(updated);
      setStatusMessage(`Uploaded new version for ${versionsDoc.original_filename}.`);
      await loadLibrary();
      await onDocumentsMutated();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not upload new version.');
    } finally {
      setUploadingVersion(false);
    }
  };

  const openAccessModal = async (doc: DocumentRecord) => {
    setAccessDoc(doc);
    setAccessLoading(true);
    setError('');
    try {
      const [pols, ppl] = await Promise.all([listDocumentPolicies(doc.id), listSharePrincipals()]);
      setPolicies(pols);
      setPrincipals(ppl);
      if (ppl.users.length > 0) {
        setPrincipalType('user');
        setPrincipalId(ppl.users[0].id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'You do not have permission to view access policies for this file.');
    } finally {
      setAccessLoading(false);
    }
  };

  const handleGrantPolicy = async (e: FormEvent) => {
    e.preventDefault();
    if (!accessDoc) return;
    const resolvedId = principalType === 'org' ? user.org_id : principalId;
    if (!resolvedId) return;
    setAccessLoading(true);
    setError('');
    try {
      await grantDocumentPolicy(accessDoc.id, {
        principal_type: principalType,
        principal_id: resolvedId,
        permission: permissionLevel,
      });
      const updated = await listDocumentPolicies(accessDoc.id);
      setPolicies(updated);
      setStatusMessage('Access rule added.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not grant permission.');
    } finally {
      setAccessLoading(false);
    }
  };

  const handleRevokePolicy = async (policyId: string) => {
    if (!accessDoc) return;
    setAccessLoading(true);
    try {
      await revokeDocumentPolicy(accessDoc.id, policyId);
      setPolicies((prev) => prev.filter((p) => p.id !== policyId));
      setStatusMessage('Access rule removed.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not remove access rule.');
    } finally {
      setAccessLoading(false);
    }
  };

  const describePrincipal = (pol: DocumentPolicyRecord): string => {
    if (pol.principal_type === 'org') return `All employees (${user.organization_name || 'Organization'})`;
    if (pol.principal_type === 'user') {
      const u = principals?.users.find((item) => item.id === pol.principal_id);
      return u ? `${u.full_name} (${u.email})` : `Colleague (${pol.principal_id.slice(0, 8)})`;
    }
    if (pol.principal_type === 'department') {
      const d = principals?.departments.find((item) => item.id === pol.principal_id);
      return d ? `Department: ${d.name} (${d.code})` : `Department (${pol.principal_id.slice(0, 8)})`;
    }
    if (pol.principal_type === 'group') {
      const g = principals?.groups.find((item) => item.id === pol.principal_id);
      return g ? `Group: ${g.name}` : `Group (${pol.principal_id.slice(0, 8)})`;
    }
    return `${pol.principal_type}: ${pol.principal_id.slice(0, 8)}`;
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const startIdx = total === 0 ? 0 : page * pageSize + 1;
  const endIdx = Math.min(total, (page + 1) * pageSize);

  return (
    <div className="workspace-stack">
      <div className="dedicated-white-panel">
        <div className="dedicated-view-header">
          <div>
            <h2>My Documents</h2>
            <p className="rag-subtitle">
              Browse, filter, preview, manage permissions, and export documents you are authorized to access.
            </p>
          </div>
          <div className="dedicated-toolbar-actions">
            <WhatIsThisHelp
              title="About Document Library"
              summary="Status badges update automatically as uploaded files pass antivirus checks, text/OCR reading, and search indexing. Only users with matching organization, department, or shared permissions can see each file."
            />
            {!isAuditor && (
              <button type="button" className="action-capsule-black" onClick={onOpenUpload}>
                <Plus size={14} aria-hidden="true" />
                <span>Upload Documents</span>
              </button>
            )}
          </div>
        </div>

        <form className="library-controls-stack" onSubmit={submitSearch}>
          <search className="library-search-row">
            <label htmlFor={searchId} className="sr-only">
              Search documents by filename, title, or category
            </label>
            <div className="rag-input-with-icon">
              <Search size={15} aria-hidden="true" />
              <input
                id={searchId}
                type="search"
                className="rag-text-input"
                placeholder="Search documents by filename, title, or category..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <button type="submit" className="action-capsule-black">
              Apply
            </button>
            <button type="button" className="dedicated-pill-btn" onClick={resetFilters}>
              Clear Filters
            </button>
          </search>

          <div className="library-filter-grid">
            <div className="form-field-compact">
              <label htmlFor={deptFilterId}>Department</label>
              <select
                id={deptFilterId}
                className="ent-select"
                value={departmentId}
                onChange={(e) => {
                  setDepartmentId(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All departments</option>
                {departments.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.code})
                  </option>
                ))}
              </select>
            </div>

            <div className="form-field-compact">
              <label htmlFor={catFilterId}>Category</label>
              <input
                id={catFilterId}
                type="text"
                className="ent-input"
                placeholder="Any category"
                value={category}
                onChange={(e) => {
                  setCategory(e.target.value);
                  setPage(0);
                }}
              />
            </div>

            <div className="form-field-compact">
              <label htmlFor={clsFilterId}>Classification</label>
              <select
                id={clsFilterId}
                className="ent-select"
                value={classification}
                onChange={(e) => {
                  setClassification(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All levels</option>
                {CLASSIFICATION_OPTIONS.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="form-field-compact">
              <label htmlFor={typeFilterId}>File Type</label>
              <select
                id={typeFilterId}
                className="ent-select"
                value={fileExt}
                onChange={(e) => {
                  setFileExt(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All formats</option>
                <option value="pdf">PDF</option>
                <option value="docx">Word (DOCX)</option>
                <option value="xlsx">Excel (XLSX)</option>
                <option value="csv">CSV</option>
                <option value="txt">Text (TXT)</option>
                <option value="png">Image (PNG)</option>
                <option value="jpg">Image (JPG)</option>
              </select>
            </div>

            <div className="form-field-compact">
              <label htmlFor={statusFilterId}>Status</label>
              <select
                id={statusFilterId}
                className="ent-select"
                value={processingStatus}
                onChange={(e) => {
                  setProcessingStatus(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">All statuses</option>
                <option value="indexed">Indexed</option>
                <option value="processing">Processing</option>
                <option value="failed">Failed</option>
                {user.role === 'system_admin' && <option value="quarantined">Quarantined</option>}
              </select>
            </div>

            <div className="form-field-compact">
              <label htmlFor={fromDateId}>Uploaded From</label>
              <input
                id={fromDateId}
                type="date"
                className="ent-input"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setPage(0);
                }}
              />
            </div>

            <div className="form-field-compact">
              <label htmlFor={toDateId}>Uploaded To</label>
              <input
                id={toDateId}
                type="date"
                className="ent-input"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setPage(0);
                }}
              />
            </div>
          </div>
        </form>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
          </div>
        )}

        <div className="visually-hidden" role="status" aria-live="polite">
          {statusMessage || `Showing ${startIdx} to ${endIdx} of ${total} documents`}
        </div>

        {loading && items.length === 0 ? (
          <div className="rag-loading-inline">
            <LoaderCircle size={15} className="spin" aria-hidden="true" />
            <span>Loading authorized documents…</span>
          </div>
        ) : items.length === 0 ? (
          <div className="empty-state-box">
            <p>No accessible documents match your current filters.</p>
            {!isAuditor && (
              <button type="button" className="action-capsule-black" onClick={onOpenUpload}>
                Upload Your First Document
              </button>
            )}
          </div>
        ) : (
          <>
            <div
              className={`table-wrapper ${openMenuDocId ? 'menu-active' : ''}`}
              tabIndex={0}
              role="region"
              aria-labelledby="library-caption"
            >
              <table className="ent-table">
                <caption id="library-caption" className="visually-hidden">
                  Company document library ({total} accessible documents)
                </caption>
                <thead>
                  <tr>
                    <th scope="col" aria-sort={sortBy === 'original_filename' ? (sortDir === 'asc' ? 'ascending' : 'descending') : undefined}>
                      <button
                        type="button"
                        className="sort-header-btn"
                        aria-description="Sortable"
                        onClick={() => toggleSort('original_filename')}
                      >
                        Document Name
                      </button>
                    </th>
                    <th scope="col">Format</th>
                    <th scope="col" aria-sort={sortBy === 'created_at' ? (sortDir === 'asc' ? 'ascending' : 'descending') : undefined}>
                      <button
                        type="button"
                        className="sort-header-btn"
                        aria-description="Sortable"
                        onClick={() => toggleSort('created_at')}
                      >
                        Uploaded
                      </button>
                    </th>
                    <th scope="col">Owner</th>
                    <th scope="col">Department</th>
                    <th scope="col" aria-sort={sortBy === 'classification_level' ? (sortDir === 'asc' ? 'ascending' : 'descending') : undefined}>
                      <button
                        type="button"
                        className="sort-header-btn"
                        aria-description="Sortable"
                        onClick={() => toggleSort('classification_level')}
                      >
                        Classification
                      </button>
                    </th>
                    <th scope="col">Version</th>
                    <th scope="col">Status</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((doc, rowIdx) => {
                    const ver = doc.current_version;
                    const fmt = ver?.file_ext ? ver.file_ext.replace(/^\./, '').toUpperCase() : 'FILE';
                    const editable = canModifyDoc(doc);
                    const menuOpen = openMenuDocId === doc.id;
                    const menuUp = items.length >= 3 && rowIdx >= items.length - 2;
                    const hasSecondaryActions = doc.status === 'active' || editable;
                    return (
                      <tr
                        key={doc.id}
                        onContextMenu={(e) => {
                          if (!hasSecondaryActions) return;
                          e.preventDefault();
                          setOpenMenuDocId(doc.id);
                        }}
                      >
                        <th scope="row" className="doc-name-cell">
                          <div className="doc-name-stack">
                            <strong>{doc.original_filename}</strong>
                            {doc.category && <span className="cat-chip">{doc.category}</span>}
                          </div>
                        </th>
                        <td data-label="Format">
                          {fmt} · {formatBytes(ver?.size_bytes ?? 0)}
                        </td>
                        <td data-label="Uploaded">{formatShortDate(doc.created_at)}</td>
                        <td data-label="Owner">{doc.owner_name || 'Team Member'}</td>
                        <td data-label="Department">{doc.department_name || 'Org-wide'}</td>
                        <td data-label="Classification">
                          <ClassificationBadge level={doc.classification_level} />
                        </td>
                        <td data-label="Version">v{ver?.version_number ?? 1}</td>
                        <td data-label="Status">
                          <DocumentStatusPill doc={doc} />
                        </td>
                        <td data-label="Actions">
                          <div className="table-action-row" ref={menuOpen ? menuContainerRef : undefined}>
                            <button
                              type="button"
                              className="row-act-btn primary"
                              onClick={() => onPreviewDocument(doc.id)}
                              title={`Preview ${doc.original_filename}`}
                            >
                              <Eye size={13} aria-hidden="true" /> Preview
                            </button>

                            {doc.status === 'active' && (
                              <a
                                className="row-act-btn"
                                href={getDocumentDownloadUrl(doc.id)}
                                target="_blank"
                                rel="noopener noreferrer"
                                style={{ textDecoration: 'none' }}
                                title={`Open ${doc.original_filename}`}
                              >
                                <ExternalLink size={13} aria-hidden="true" /> Open
                              </a>
                            )}

                            {hasSecondaryActions && (
                              <div className="context-menu-anchor">
                                <button
                                  type="button"
                                  className="row-act-btn icon-only"
                                  aria-label={`More actions for ${doc.original_filename}`}
                                  aria-haspopup="menu"
                                  aria-expanded={menuOpen}
                                  onClick={() => setOpenMenuDocId(menuOpen ? null : doc.id)}
                                >
                                  <MoreHorizontal size={14} aria-hidden="true" />
                                </button>

                                {menuOpen && (
                                  <div
                                    className={`row-context-menu ${menuUp ? 'up' : ''}`}
                                    role="menu"
                                    aria-label={`Actions for ${doc.original_filename}`}
                                  >
                                    {doc.status === 'active' && (
                                      <>
                                        <a
                                          role="menuitem"
                                          className="row-context-item"
                                          href={getDocumentDownloadUrl(doc.id)}
                                          style={{ textDecoration: 'none' }}
                                          onClick={() => setOpenMenuDocId(null)}
                                        >
                                          <Download size={13} aria-hidden="true" /> Download Original
                                        </a>
                                        <button
                                          type="button"
                                          role="menuitem"
                                          className="row-context-item"
                                          onClick={() => {
                                            setOpenMenuDocId(null);
                                            onOpenExtractedData(doc);
                                          }}
                                        >
                                          <FileSpreadsheet size={13} aria-hidden="true" /> Extracted Data
                                        </button>
                                        <button
                                          type="button"
                                          role="menuitem"
                                          className="row-context-item"
                                          onClick={() => {
                                            setOpenMenuDocId(null);
                                            void openVersionsModal(doc);
                                          }}
                                        >
                                          <History size={13} aria-hidden="true" /> Versions
                                        </button>
                                      </>
                                    )}

                                    {editable && doc.status === 'active' && (
                                      <button
                                        type="button"
                                        role="menuitem"
                                        className="row-context-item"
                                        disabled={reindexingId === doc.id}
                                        onClick={() => {
                                          setOpenMenuDocId(null);
                                          void handleReindex(doc);
                                        }}
                                      >
                                        <RotateCw
                                          size={13}
                                          className={reindexingId === doc.id ? 'spin' : ''}
                                          aria-hidden="true"
                                        />{' '}
                                        Reindex
                                      </button>
                                    )}

                                    {editable && (
                                      <>
                                        <button
                                          type="button"
                                          role="menuitem"
                                          className="row-context-item"
                                          onClick={() => {
                                            setOpenMenuDocId(null);
                                            void openAccessModal(doc);
                                          }}
                                        >
                                          <Users size={13} aria-hidden="true" /> Manage Access
                                        </button>
                                        <button
                                          type="button"
                                          role="menuitem"
                                          className="row-context-item danger"
                                          onClick={() => {
                                            setOpenMenuDocId(null);
                                            setDeleteTarget(doc);
                                          }}
                                        >
                                          <Trash2 size={13} aria-hidden="true" /> Delete Permanently
                                        </button>
                                      </>
                                    )}
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="pagination-bar">
              <span>
                Showing <strong>{startIdx}</strong>–<strong>{endIdx}</strong> of <strong>{total}</strong> documents
              </span>
              <div className="pagination-buttons">
                <button
                  type="button"
                  className="dedicated-pill-btn"
                  disabled={page === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                >
                  <ChevronLeft size={14} aria-hidden="true" /> Previous
                </button>
                <span className="page-indicator">
                  Page {page + 1} of {totalPages}
                </span>
                <button
                  type="button"
                  className="dedicated-pill-btn"
                  disabled={page + 1 >= totalPages}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next <ChevronRight size={14} aria-hidden="true" />
                </button>
              </div>
            </div>
          </>
        )}
      </div>

      {/* Delete confirmation modal */}
      <EnterpriseDialog
        open={deleteTarget !== null}
        title="Delete document permanently?"
        onClose={() => setDeleteTarget(null)}
        maxWidth="460px"
      >
        {deleteTarget && (
          <div className="confirm-stack">
            <p>
              This permanently removes <strong>{deleteTarget.original_filename}</strong>, all stored versions, extracted text, and search index entries.
            </p>
            {deleteTarget.legal_hold && (
              <div className="error-banner" role="alert">
                This file is under legal hold and cannot be deleted.
              </div>
            )}
            <div className="preview-modal-actions">
              <button
                type="button"
                className="dedicated-pill-btn"
                autoFocus
                onClick={() => setDeleteTarget(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="action-capsule-danger"
                disabled={deleting || deleteTarget.legal_hold}
                onClick={confirmDelete}
              >
                {deleting ? 'Deleting…' : 'Confirm Delete'}
              </button>
            </div>
          </div>
        )}
      </EnterpriseDialog>

      {/* Versions history & new version upload modal */}
      <EnterpriseDialog
        open={versionsDoc !== null}
        title={versionsDoc ? `Versions · ${versionsDoc.original_filename}` : 'Document Versions'}
        onClose={() => setVersionsDoc(null)}
        maxWidth="680px"
      >
        {versionsLoading ? (
          <div className="rag-loading-inline">
            <LoaderCircle size={15} className="spin" aria-hidden="true" />
            <span>Loading versions…</span>
          </div>
        ) : (
          <div className="confirm-stack">
            {versionsDoc && canModifyDoc(versionsDoc) && !versionsDoc.legal_hold && (
              <label className="version-upload-label">
                <span className="action-capsule-black">
                  <UploadCloud size={14} aria-hidden="true" />
                  <span>{uploadingVersion ? 'Uploading new version…' : 'Upload New Version'}</span>
                </span>
                <input
                  type="file"
                  hidden
                  disabled={uploadingVersion}
                  onChange={handleUploadNewVersion}
                />
              </label>
            )}
            <ul className="version-list" role="list">
              {versions.map((v) => (
                <li key={v.id} className="version-row">
                  <div>
                    <strong>Version {v.version_number}</strong> · {v.original_filename}
                    <div className="muted-caption">
                      {formatBytes(v.size_bytes)} · {v.extraction_method || v.processing_status} ·{' '}
                      {formatShortDate(v.created_at)}
                    </div>
                  </div>
                  <span className="meta-chip subtle">{v.processing_status}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </EnterpriseDialog>

      {/* Manage Access modal */}
      <EnterpriseDialog
        open={accessDoc !== null}
        title={accessDoc ? `Manage Access · ${accessDoc.original_filename}` : 'Manage Access'}
        onClose={() => setAccessDoc(null)}
        maxWidth="680px"
      >
        {accessLoading ? (
          <div className="rag-loading-inline">
            <LoaderCircle size={15} className="spin" aria-hidden="true" />
            <span>Loading access permissions…</span>
          </div>
        ) : (
          <div className="confirm-stack">
            {accessDoc && (
              <p className="muted-caption">
                Default visibility is <strong><ClassificationBadge level={accessDoc.classification_level} /></strong>. Add explicit access grants below for specific colleagues, departments, or groups.
              </p>
            )}

            <form className="access-grant-form" onSubmit={handleGrantPolicy}>
              <div className="form-field-compact">
                <label htmlFor="grant-type">Share With</label>
                <select
                  id="grant-type"
                  className="ent-select"
                  value={principalType}
                  onChange={(e) => {
                    const nextType = e.target.value as 'user' | 'department' | 'group' | 'org';
                    setPrincipalType(nextType);
                    if (nextType === 'user') setPrincipalId(principals?.users[0]?.id || '');
                    else if (nextType === 'department') setPrincipalId(principals?.departments[0]?.id || '');
                    else if (nextType === 'group') setPrincipalId(principals?.groups[0]?.id || '');
                    else setPrincipalId(user.org_id);
                  }}
                >
                  <option value="user">Individual Colleague</option>
                  <option value="department">Department</option>
                  <option value="group">Team Group</option>
                  <option value="org">Whole Organization</option>
                </select>
              </div>

              {principalType !== 'org' && (
                <div className="form-field-compact">
                  <label htmlFor="grant-target">Select Recipient</label>
                  <select
                    id="grant-target"
                    className="ent-select"
                    value={principalId}
                    onChange={(e) => setPrincipalId(e.target.value)}
                  >
                    {principalType === 'user' &&
                      principals?.users.map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.full_name} ({u.email})
                        </option>
                      ))}
                    {principalType === 'department' &&
                      principals?.departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name} ({d.code})
                        </option>
                      ))}
                    {principalType === 'group' &&
                      principals?.groups.map((g) => (
                        <option key={g.id} value={g.id}>
                          {g.name}
                        </option>
                      ))}
                  </select>
                </div>
              )}

              <div className="form-field-compact">
                <label htmlFor="grant-perm">Permission</label>
                <select
                  id="grant-perm"
                  className="ent-select"
                  value={permissionLevel}
                  onChange={(e) => setPermissionLevel(e.target.value as 'read' | 'write' | 'manage' | 'delete')}
                >
                  <option value="read">View &amp; Search</option>
                  <option value="write">Edit &amp; New Versions</option>
                  <option value="manage">Manage Permissions</option>
                  <option value="delete">Full Control (incl. Delete)</option>
                </select>
              </div>

              <button
                type="submit"
                className="action-capsule-black"
                disabled={principalType !== 'org' && !principalId}
              >
                Grant Access
              </button>
            </form>

            <div>
              <h3 className="subhead-sm">Explicit Grants ({policies.length})</h3>
              {policies.length === 0 ? (
                <p className="muted-caption">No custom per-user or group overrides applied.</p>
              ) : (
                <ul className="version-list" role="list">
                  {policies.map((p) => (
                    <li key={p.id} className="version-row">
                      <div>
                        <strong>{describePrincipal(p)}</strong>
                        <div className="muted-caption">Permission: {p.permission}</div>
                      </div>
                      <button
                        type="button"
                        className="row-act-btn danger"
                        onClick={() => handleRevokePolicy(p.id)}
                      >
                        Revoke
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </EnterpriseDialog>
    </div>
  );
}
