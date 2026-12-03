import { ReactNode, useEffect, useId, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  Download,
  ExternalLink,
  HelpCircle,
  LoaderCircle,
  Lock,
  MessageSquare,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import { DocumentRecord, getDocumentDownloadUrl } from '../api/client';
import { formatBytes, formatShortDate, getClassificationMeta, getHumanProcessingStatus } from '../constants/productCopy';

export function EnterpriseDialog({
  open,
  title,
  onClose,
  children,
  maxWidth = '640px',
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  maxWidth?: string;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const pointerStartedOutside = useRef(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      if (typeof dialog.showModal === 'function') {
        if (!dialog.open) {
          dialog.showModal();
        }
      } else {
        dialog.setAttribute('open', '');
      }
    } else if (dialog.open) {
      if (typeof dialog.close === 'function') {
        dialog.close();
      } else {
        dialog.removeAttribute('open');
      }
    }
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const handleClose = () => {
      dialog.returnValue = '';
      onClose();
    };
    const isOutside = (e: PointerEvent) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    const handlePointerDown = (e: PointerEvent) => {
      pointerStartedOutside.current = isOutside(e);
    };
    const handlePointerUp = (e: PointerEvent) => {
      if (!('closedBy' in HTMLDialogElement.prototype) && pointerStartedOutside.current && isOutside(e)) {
        if (typeof dialog.close === 'function') {
          dialog.close();
        } else {
          dialog.removeAttribute('open');
          onClose();
        }
      }
      pointerStartedOutside.current = false;
    };

    dialog.addEventListener('close', handleClose);
    dialog.addEventListener('pointerdown', handlePointerDown);
    dialog.addEventListener('pointerup', handlePointerUp);
    return () => {
      dialog.removeEventListener('close', handleClose);
      dialog.removeEventListener('pointerdown', handlePointerDown);
      dialog.removeEventListener('pointerup', handlePointerUp);
    };
  }, [onClose]);

  if (!open) {
    return <dialog ref={dialogRef} className="ent-dialog" aria-labelledby={titleId} />;
  }

  return (
    <dialog
      ref={dialogRef}
      className="ent-dialog"
      style={{ '--dialog-max-width': maxWidth } as React.CSSProperties}
      aria-labelledby={titleId}
      {...({ closedby: 'any' } as Record<string, string>)}
    >
      <div className="ent-dialog-surface">
        <header className="ent-dialog-header">
          <h1 id={titleId} className="ent-dialog-title">
            {title}
          </h1>
          <button
            type="button"
            className="ent-dialog-close"
            onClick={() => {
              if (dialogRef.current && typeof dialogRef.current.close === 'function' && dialogRef.current.open) {
                dialogRef.current.close();
              } else {
                onClose();
              }
            }}
            aria-label={`Close ${title}`}
          >
            <X size={16} aria-hidden="true" />
            <span>Close</span>
          </button>
        </header>
        <div className="ent-dialog-body">{children}</div>
      </div>
    </dialog>
  );
}

export function WhatIsThisHelp({
  label = 'What is this?',
  title,
  summary,
}: {
  label?: string;
  title: string;
  summary: string;
}) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const wrapperRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    const onClick = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onClick);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onClick);
    };
  }, [open]);

  return (
    <div className="help-hint-anchor" ref={wrapperRef}>
      <button
        type="button"
        className="help-hint-trigger"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((prev) => !prev)}
      >
        <HelpCircle size={14} aria-hidden="true" />
        <span>{label}</span>
      </button>
      {open && (
        <div id={panelId} className="help-hint-card" role="note">
          <div className="help-hint-card-head">
            <strong>{title}</strong>
            <button
              type="button"
              className="help-hint-close"
              onClick={() => setOpen(false)}
              aria-label="Dismiss explanation"
            >
              <X size={13} aria-hidden="true" />
            </button>
          </div>
          <p>{summary}</p>
        </div>
      )}
    </div>
  );
}

export function DocumentStatusPill({ doc }: { doc: DocumentRecord }) {
  const info = getHumanProcessingStatus(doc);
  return (
    <span className={`ent-status-pill ent-tone-${info.tone}`} title={info.detail}>
      {info.key === 'indexed' && <CheckCircle2 size={12} aria-hidden="true" />}
      {info.key === 'quarantined' && <Lock size={12} aria-hidden="true" />}
      {info.key === 'failed' && <AlertTriangle size={12} aria-hidden="true" />}
      {(info.key === 'scanning' || info.key === 'processing' || info.key === 'extracting' || info.key === 'indexing') && (
        <LoaderCircle size={12} className="spin" aria-hidden="true" />
      )}
      {info.key === 'uploaded' && <Clock3 size={12} aria-hidden="true" />}
      <span>{info.label}</span>
    </span>
  );
}

export function ClassificationBadge({ level }: { level: string }) {
  const meta = getClassificationMeta(level);
  const restricted = level === 'confidential' || level === 'restricted';
  return (
    <span
      className={`ent-class-pill ${restricted ? 'sensitive' : 'standard'}`}
      title={meta.description}
    >
      {restricted ? <ShieldAlert size={11} aria-hidden="true" /> : <ShieldCheck size={11} aria-hidden="true" />}
      <span>{meta.label}</span>
    </span>
  );
}

export function DocumentPreviewDialog({
  doc,
  open,
  loading,
  onClose,
  onOpenExtractedData,
  onAskAboutDocument,
}: {
  doc: DocumentRecord | null;
  open: boolean;
  loading?: boolean;
  onClose: () => void;
  onOpenExtractedData: (doc: DocumentRecord) => void;
  onAskAboutDocument: (doc: DocumentRecord) => void;
}) {
  if (!open) {
    return <EnterpriseDialog open={false} title="Document Preview" onClose={onClose}><div /></EnterpriseDialog>;
  }

  const ver = doc?.current_version;
  const isQuarantined = doc?.status === 'quarantined';
  const clsMeta = getClassificationMeta(doc?.classification_level);

  return (
    <EnterpriseDialog
      open={open}
      title={doc ? doc.original_filename : 'Document Preview'}
      onClose={onClose}
      maxWidth="780px"
    >
      {loading && (
        <div className="rag-loading-inline">
          <LoaderCircle size={16} className="spin" aria-hidden="true" />
          <span>Loading document preview…</span>
        </div>
      )}

      {!loading && doc && (
        <div className="preview-modal-stack">
          <div className="preview-meta-grid">
            <div>
              <span className="meta-k">Department</span>
              <strong>{doc.department_name || 'Organization-wide'}</strong>
            </div>
            <div>
              <span className="meta-k">Classification</span>
              <ClassificationBadge level={doc.classification_level} />
            </div>
            <div>
              <span className="meta-k">Version &amp; Size</span>
              <strong>
                v{ver?.version_number ?? 1} · {formatBytes(ver?.size_bytes ?? 0)}
              </strong>
            </div>
            <div>
              <span className="meta-k">Status</span>
              <DocumentStatusPill doc={doc} />
            </div>
            <div>
              <span className="meta-k">Owner</span>
              <strong>{doc.owner_name || 'Authorized Team Member'}</strong>
            </div>
            <div>
              <span className="meta-k">Uploaded</span>
              <strong>{formatShortDate(doc.created_at)}</strong>
            </div>
          </div>

          <p className="muted-caption">{clsMeta.description}</p>

          {isQuarantined ? (
            <div className="quarantine-banner" role="status">
              <span>
                This file is currently in security quarantine. Content preview and downloads remain blocked until verified clean.
              </span>
            </div>
          ) : (
            <div className="preview-text-box" role="region" aria-label="Document content preview" tabIndex={0}>
              <pre>{doc.text || 'No readable text preview is available for this version yet.'}</pre>
            </div>
          )}

          <div className="preview-modal-actions">
            {doc.status === 'active' && (
              <>
                <button
                  type="button"
                  className="action-capsule-black"
                  onClick={() => {
                    onClose();
                    onOpenExtractedData(doc);
                  }}
                >
                  <ExternalLink size={14} aria-hidden="true" />
                  <span>Open Extracted Data</span>
                </button>
                <button
                  type="button"
                  className="dedicated-pill-btn"
                  onClick={() => {
                    onClose();
                    onAskAboutDocument(doc);
                  }}
                >
                  <MessageSquare size={14} aria-hidden="true" />
                  <span>Ask AI About This File</span>
                </button>
                <a className="dedicated-pill-btn" href={getDocumentDownloadUrl(doc.id)} style={{ textDecoration: 'none' }}>
                  <Download size={14} aria-hidden="true" />
                  <span>Download Original</span>
                </a>
              </>
            )}
          </div>
        </div>
      )}
    </EnterpriseDialog>
  );
}
