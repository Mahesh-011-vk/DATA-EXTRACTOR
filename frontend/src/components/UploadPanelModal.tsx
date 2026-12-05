import { ChangeEvent, DragEvent, useId, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, LoaderCircle, ShieldCheck, UploadCloud, X } from 'lucide-react';
import {
  ApiError,
  DepartmentRecord,
  DocumentRecord,
  fetchIngestionJob,
  uploadEnterpriseDocument,
} from '../api/client';
import { CLASSIFICATION_OPTIONS, formatBytes, getClassificationMeta } from '../constants/productCopy';
import { EnterpriseDialog } from './EnterpriseUi';

const MAX_BYTES = 20 * 1024 * 1024;
const ACCEPT = '.pdf,.docx,.txt,.csv,.xlsx,.png,.jpg,.jpeg,.webp,.tif,.tiff';
const ACCEPTED_SET = new Set(ACCEPT.split(','));

type UploadQueueItem = {
  id: string;
  file: File;
  status: 'pending' | 'uploading' | 'tracking' | 'done' | 'quarantined' | 'error';
  stageLabel: string;
  progressPct: number;
  error?: string;
  document?: DocumentRecord;
};

function friendlyStageLabel(stage?: string): string {
  switch ((stage || '').toLowerCase()) {
    case 'queued':
      return 'Uploaded · Queued for indexing';
    case 'extracting':
      return 'Processing · Reading text & OCR';
    case 'chunking':
    case 'embedding':
      return 'Extracting text & preparing search';
    case 'indexing':
      return 'Creating search index';
    case 'indexed':
      return 'Indexed & ready for search';
    case 'quarantined':
    case 'blocked_quarantine':
      return 'Quarantined';
    case 'failed':
      return 'Failed';
    default:
      return stage || 'Processing';
  }
}

export function UploadPanelModal({
  open,
  departments,
  defaultClassification,
  defaultDepartmentId,
  onClose,
  onUploaded,
}: {
  open: boolean;
  departments: DepartmentRecord[];
  defaultClassification?: string;
  defaultDepartmentId?: string | null;
  onClose: () => void;
  onUploaded: (doc: DocumentRecord) => Promise<void> | void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const classSelectId = useId();
  const deptSelectId = useId();
  const categoryInputId = useId();

  const [classification, setClassification] = useState(defaultClassification || 'department');
  const [departmentId, setDepartmentId] = useState(defaultDepartmentId || '');
  const [category, setCategory] = useState('');
  const [dragging, setDragging] = useState(false);
  const [queue, setQueue] = useState<UploadQueueItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [bannerError, setBannerError] = useState('');

  const clsMeta = getClassificationMeta(classification);

  const enqueueFiles = (files: FileList | File[]) => {
    setBannerError('');
    const added: UploadQueueItem[] = [];
    for (const f of Array.from(files)) {
      const ext = `.${f.name.split('.').pop()?.toLowerCase() || ''}`;
      if (!ACCEPTED_SET.has(ext)) {
        setBannerError(
          `${f.name}: unsupported format. Allowed: PDF, Word (DOCX), TXT, CSV, Excel (XLSX), PNG, JPG, WEBP, TIFF.`,
        );
        continue;
      }
      if (f.size > MAX_BYTES) {
        setBannerError(`${f.name}: exceeds the 20 MB per-file limit.`);
        continue;
      }
      added.push({
        id: `${f.name}-${f.size}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        file: f,
        status: 'pending',
        stageLabel: 'Ready to upload',
        progressPct: 0,
      });
    }
    if (added.length > 0) {
      setQueue((prev) => [...prev, ...added]);
    }
  };

  const onFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files?.length) {
      enqueueFiles(e.target.files);
      e.target.value = '';
    }
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files?.length) {
      enqueueFiles(e.dataTransfer.files);
    }
  };

  const removeQueueItem = (id: string) => {
    setQueue((prev) => prev.filter((item) => item.id !== id));
  };

  const updateQueueItem = (id: string, patch: Partial<UploadQueueItem>) => {
    setQueue((prev) => prev.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  };

  const pollJobBriefly = async (itemId: string, jobId: string) => {
    for (let attempt = 0; attempt < 25; attempt++) {
      await new Promise((resolve) => setTimeout(resolve, 1200));
      try {
        const job = await fetchIngestionJob(jobId);
        if (job.status === 'indexed') {
          updateQueueItem(itemId, {
            status: 'done',
            stageLabel: 'Indexed & ready for search',
            progressPct: 100,
          });
          return;
        }
        if (job.status === 'failed' || job.status === 'quarantined') {
          updateQueueItem(itemId, {
            status: job.status === 'quarantined' ? 'quarantined' : 'error',
            stageLabel: friendlyStageLabel(job.status),
            progressPct: job.progress_pct,
            error: job.error_detail || 'Processing did not complete.',
          });
          return;
        }
        updateQueueItem(itemId, {
          status: 'tracking',
          stageLabel: friendlyStageLabel(job.current_stage),
          progressPct: job.progress_pct,
        });
      } catch {
        return;
      }
    }
  };

  const startUpload = async () => {
    const pending = queue.filter((q) => q.status === 'pending');
    if (pending.length === 0 || busy) return;
    setBusy(true);
    setBannerError('');

    for (const item of pending) {
      updateQueueItem(item.id, {
        status: 'uploading',
        stageLabel: 'Security scanning & uploading…',
        progressPct: 10,
      });
      try {
        const doc = await uploadEnterpriseDocument(item.file, classification, {
          departmentId: departmentId || undefined,
          category: category.trim() || undefined,
        });
        await onUploaded(doc);

        if (doc.status === 'quarantined') {
          updateQueueItem(item.id, {
            status: 'quarantined',
            stageLabel: 'Quarantined',
            progressPct: 0,
            error: 'Stored in quarantine because security scanning flagged the file or was unavailable.',
            document: doc,
          });
          continue;
        }

        const job = doc.latest_ingestion_job;
        if (job && job.status === 'failed') {
          updateQueueItem(item.id, {
            status: 'error',
            stageLabel: friendlyStageLabel('failed'),
            progressPct: job.progress_pct,
            error: job.error_detail || 'Processing did not complete.',
            document: doc,
          });
        } else if (job && job.status !== 'indexed') {
          updateQueueItem(item.id, {
            status: 'tracking',
            stageLabel: friendlyStageLabel(job.current_stage),
            progressPct: job.progress_pct,
            document: doc,
          });
          void pollJobBriefly(item.id, job.id).then(() => onUploaded(doc));
        } else {
          updateQueueItem(item.id, {
            status: 'done',
            stageLabel: job ? friendlyStageLabel(job.current_stage) : 'Extracted & saved',
            progressPct: job?.progress_pct ?? 100,
            document: doc,
          });
        }
      } catch (err) {
        const msg = err instanceof ApiError ? err.message : 'Upload failed.';
        updateQueueItem(item.id, {
          status: 'error',
          stageLabel: 'Upload rejected',
          error: msg,
        });
        if (err instanceof ApiError && err.status === 401) {
          setBusy(false);
          onClose();
          return;
        }
      }
    }
    setBusy(false);
  };

  return (
    <EnterpriseDialog open={open} title="Upload Documents" onClose={onClose} maxWidth="720px">
      <div className="upload-modal-stack">
        <div className="info-callout">
          <ShieldCheck size={16} aria-hidden="true" />
          <div>
            <strong>Security Scanning &amp; Processing</strong>
            <p>
              Every uploaded file undergoes antivirus scanning, text/OCR extraction, and search indexing automatically. Uploaded files stay private inside your organization workspace.
            </p>
          </div>
        </div>

        {bannerError && (
          <div className="error-banner" role="alert">
            <span>{bannerError}</span>
          </div>
        )}

        <div
          className={`upload-drop-area ${dragging ? 'dragging' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <UploadCloud size={26} aria-hidden="true" />
          <strong>Drag and drop one or more files here</strong>
          <span>Accepted: PDF, DOCX, TXT, CSV, XLSX, PNG, JPG, WEBP, TIFF · Max 20 MB per file</span>
          <button
            type="button"
            className="dedicated-pill-btn primary"
            onClick={() => inputRef.current?.click()}
          >
            Browse Files
          </button>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept={ACCEPT}
            onChange={onFileChange}
            hidden
          />
        </div>

        <div className="upload-meta-grid">
          <div className="form-field-group">
            <label htmlFor={classSelectId}>Classification Level</label>
            <select
              id={classSelectId}
              className="ent-select"
              value={classification}
              onChange={(e) => setClassification(e.target.value)}
            >
              {CLASSIFICATION_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <small className="field-helper">{clsMeta.description}</small>
          </div>

          <div className="form-field-group">
            <label htmlFor={deptSelectId}>Department</label>
            <select
              id={deptSelectId}
              className="ent-select"
              value={departmentId}
              onChange={(e) => setDepartmentId(e.target.value)}
            >
              <option value="">Default user department</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.code})
                </option>
              ))}
            </select>
            <small className="field-helper">Controls which department team can access Department-level files.</small>
          </div>

          <div className="form-field-group">
            <label htmlFor={categoryInputId}>Document Category (optional)</label>
            <input
              id={categoryInputId}
              type="text"
              className="ent-input"
              placeholder="e.g. Contracts, Invoices, HR Policy"
              list="ent-category-suggestions"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            />
            <datalist id="ent-category-suggestions">
              <option value="Contracts" />
              <option value="Invoices" />
              <option value="Policies" />
              <option value="Reports" />
              <option value="HR" />
              <option value="Technical" />
            </datalist>
            <small className="field-helper">Makes filtering inside My Documents effortless.</small>
          </div>
        </div>

        {queue.length > 0 && (
          <ul className="upload-queue-list" aria-live="polite" role="list">
            {queue.map((item) => (
              <li key={item.id} className="upload-queue-item">
                <div className="upload-queue-top">
                  <div>
                    <strong>{item.file.name}</strong>
                    <span className="muted-inline"> · {formatBytes(item.file.size)}</span>
                  </div>
                  <div className="upload-queue-right">
                    <span className="queue-stage-text">
                      {item.status === 'done' && <CheckCircle2 size={13} aria-hidden="true" />}
                      {(item.status === 'uploading' || item.status === 'tracking') && (
                        <LoaderCircle size={13} className="spin" aria-hidden="true" />
                      )}
                      {(item.status === 'error' || item.status === 'quarantined') && (
                        <AlertTriangle size={13} aria-hidden="true" />
                      )}
                      <span>{item.stageLabel}</span>
                    </span>
                    {item.status === 'pending' && !busy && (
                      <button
                        type="button"
                        className="icon-clear-btn"
                        aria-label={`Remove ${item.file.name}`}
                        onClick={() => removeQueueItem(item.id)}
                      >
                        <X size={14} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                </div>
                {(item.status === 'uploading' || item.status === 'tracking' || item.status === 'done') && (
                  <progress max={100} value={item.progressPct} className="ent-progress-bar" />
                )}
                {item.error && <p className="queue-error-text">{item.error}</p>}
              </li>
            ))}
          </ul>
        )}

        <div className="preview-modal-actions">
          <button
            type="button"
            className="action-capsule-black"
            disabled={busy || !queue.some((q) => q.status === 'pending')}
            onClick={startUpload}
          >
            {busy ? (
              <>
                <LoaderCircle size={14} className="spin" aria-hidden="true" />
                <span>Uploading…</span>
              </>
            ) : (
              <>
                <UploadCloud size={14} aria-hidden="true" />
                <span>Upload &amp; Process ({queue.filter((q) => q.status === 'pending').length})</span>
              </>
            )}
          </button>
          <button type="button" className="dedicated-pill-btn" onClick={onClose}>
            Done
          </button>
        </div>
      </div>
    </EnterpriseDialog>
  );
}
