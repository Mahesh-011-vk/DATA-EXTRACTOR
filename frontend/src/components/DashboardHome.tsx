import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock3,
  FileText,
  FolderOpen,
  HelpCircle,
  Lock,
  MessageSquare,
  Search,
  Sparkles,
  UploadCloud,
} from 'lucide-react';
import { ConversationSummary, DocumentRecord, DocumentStats, UserProfile } from '../api/client';
import { formatRoleLabel, formatShortDate, NavSection } from '../constants/productCopy';
import { ClassificationBadge, DocumentStatusPill } from './EnterpriseUi';

export function DashboardHome({
  user,
  stats,
  recentDocuments,
  conversations,
  onNavigate,
  onOpenUpload,
  onPreviewDocument,
  onOpenConversation,
  onOpenTour,
  onLoadSample,
}: {
  user: UserProfile;
  stats: DocumentStats | null;
  recentDocuments: DocumentRecord[];
  conversations: ConversationSummary[];
  onNavigate: (nav: NavSection) => void;
  onOpenUpload: () => void;
  onPreviewDocument: (docId: string) => Promise<void>;
  onOpenConversation: (conversationId: string) => void;
  onOpenTour: () => void;
  onLoadSample?: (filename: string, sampleUrl: string) => Promise<void>;
}) {
  const showOnboardingBanner = user.preferences?.onboarding_completed !== true;
  const firstName = user.full_name?.trim().split(/\s+/)[0] || 'there';

  return (
    <div className="workspace-stack">
      <section className="card-white welcome-hero-card" aria-labelledby="welcome-heading">
        <div className="welcome-hero-main">
          <div className="welcome-badges">
            <span className="meta-chip">{user.organization_name || 'Organization Workspace'}</span>
            <span className="meta-chip subtle">{formatRoleLabel(user.role)}</span>
            {user.department_name && <span className="meta-chip subtle">{user.department_name}</span>}
          </div>
          <h2 id="welcome-heading" className="welcome-title">
            Welcome back, {firstName}
          </h2>
          <p className="welcome-subtitle">
            Upload company files, find information inside contracts or scanned PDFs, inspect extracted figures, and ask questions grounded in documents you have permission to view.
          </p>
        </div>

        <div className="welcome-hero-aside">
          <button type="button" className="action-capsule-black" onClick={onOpenUpload}>
            <UploadCloud size={15} aria-hidden="true" />
            <span>Upload Documents</span>
          </button>
          <button type="button" className="dedicated-pill-btn primary" onClick={() => onNavigate('chat')}>
            <Sparkles size={14} aria-hidden="true" />
            <span>Ask AI a Question</span>
          </button>
          <button
            type="button"
            className="dedicated-pill-btn"
            onClick={onOpenTour}
          >
            <HelpCircle size={14} aria-hidden="true" />
            <span>{showOnboardingBanner ? 'Start Quick Tour' : 'View Getting Started Guide'}</span>
          </button>
        </div>
      </section>

      <section aria-label="Quick actions" className="quick-actions-grid">
        <button type="button" className="quick-action-card" onClick={onOpenUpload}>
          <div className="quick-action-icon">
            <UploadCloud size={18} aria-hidden="true" />
          </div>
          <div className="quick-action-copy">
            <strong>Upload Documents</strong>
            <span>Add PDFs, Word, spreadsheets, or scanned images</span>
          </div>
          <ArrowRight size={15} className="quick-arrow" aria-hidden="true" />
        </button>

        <button type="button" className="quick-action-card" onClick={() => onNavigate('search')}>
          <div className="quick-action-icon">
            <Search size={18} aria-hidden="true" />
          </div>
          <div className="quick-action-copy">
            <strong>Find Documents</strong>
            <span>Search contracts, clauses, invoice numbers, or concepts</span>
          </div>
          <ArrowRight size={15} className="quick-arrow" aria-hidden="true" />
        </button>

        <button type="button" className="quick-action-card" onClick={() => onNavigate('chat')}>
          <div className="quick-action-icon">
            <Sparkles size={18} aria-hidden="true" />
          </div>
          <div className="quick-action-copy">
            <strong>Ask AI</strong>
            <span>Get plain-English answers with verified page citations</span>
          </div>
          <ArrowRight size={15} className="quick-arrow" aria-hidden="true" />
        </button>

        <button type="button" className="quick-action-card" onClick={() => onNavigate('documents')}>
          <div className="quick-action-icon">
            <FolderOpen size={18} aria-hidden="true" />
          </div>
          <div className="quick-action-copy">
            <strong>Open Document Library</strong>
            <span>Filter, preview, share access, or export extracted files</span>
          </div>
          <ArrowRight size={15} className="quick-arrow" aria-hidden="true" />
        </button>
      </section>

      <section aria-label="Document library statistics" className="stats-strip-grid">
        <div className="stat-tile-card">
          <span className="stat-tile-label">
            <FileText size={14} aria-hidden="true" /> Total Accessible
          </span>
          <strong className="stat-tile-value">{stats ? stats.total_accessible : '—'}</strong>
          <small className="stat-tile-sub">Authorized in your workspace</small>
        </div>

        <div className="stat-tile-card">
          <span className="stat-tile-label">
            <CheckCircle2 size={14} aria-hidden="true" /> Indexed &amp; Searchable
          </span>
          <strong className="stat-tile-value">{stats ? stats.indexed_count : '—'}</strong>
          <small className="stat-tile-sub">Ready for Find Documents &amp; Ask AI</small>
        </div>

        <div className="stat-tile-card">
          <span className="stat-tile-label">
            <Clock3 size={14} aria-hidden="true" /> Being Processed
          </span>
          <strong className="stat-tile-value">{stats ? stats.processing_count : '—'}</strong>
          <small className="stat-tile-sub">Queued or running OCR &amp; indexing</small>
        </div>

        <div className="stat-tile-card">
          <span className="stat-tile-label">
            <AlertTriangle size={14} aria-hidden="true" /> Failed Jobs
          </span>
          <strong className="stat-tile-value">{stats ? stats.failed_count : '—'}</strong>
          <small className="stat-tile-sub">Files needing reindex or review</small>
        </div>

        {stats?.can_view_quarantined && (
          <div className="stat-tile-card warning">
            <span className="stat-tile-label">
              <Lock size={14} aria-hidden="true" /> Quarantined
            </span>
            <strong className="stat-tile-value">{stats.quarantined_count}</strong>
            <small className="stat-tile-sub">Blocked by malware safety policy</small>
          </div>
        )}
      </section>

      <div className="dashboard-two-col">
        <section className="card-white panel-stretch" aria-labelledby="recent-docs-heading">
          <div className="section-head-row">
            <div>
              <h2 id="recent-docs-heading" className="section-title">
                Recent Documents
              </h2>
              <p className="section-desc">Latest files you uploaded or have permission to access.</p>
            </div>
            <button type="button" className="dedicated-pill-btn" onClick={() => onNavigate('documents')}>
              View All
            </button>
          </div>

          {recentDocuments.length > 0 ? (
            <ul className="recent-list" role="list">
              {recentDocuments.slice(0, 6).map((doc) => (
                <li key={doc.id} className="recent-list-row">
                  <div className="recent-row-main">
                    <strong className="recent-doc-title">{doc.original_filename}</strong>
                    <div className="recent-doc-meta">
                      <span>{doc.department_name || 'Organization-wide'}</span>
                      <span>·</span>
                      <ClassificationBadge level={doc.classification_level} />
                      <span>·</span>
                      <span>{formatShortDate(doc.created_at)}</span>
                    </div>
                  </div>
                  <div className="recent-row-actions">
                    <DocumentStatusPill doc={doc} />
                    <button
                      type="button"
                      className="dedicated-pill-btn primary"
                      onClick={() => onPreviewDocument(doc.id)}
                    >
                      View
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="empty-state-box">
              <p>No documents in your workspace yet.</p>
              <div className="empty-state-actions">
                <button type="button" className="action-capsule-black" onClick={onOpenUpload}>
                  Upload Documents
                </button>
                {onLoadSample && (
                  <>
                    <button
                      type="button"
                      className="dedicated-pill-btn"
                      onClick={() => onLoadSample('acme_corp_contract.txt', '/samples/acme_corp_contract.txt')}
                    >
                      Try Sample Contract
                    </button>
                    <button
                      type="button"
                      className="dedicated-pill-btn"
                      onClick={() => onLoadSample('quarterly_financials_2026.csv', '/samples/quarterly_financials_2026.csv')}
                    >
                      Try Sample Spreadsheet
                    </button>
                  </>
                )}
              </div>
            </div>
          )}
        </section>

        <section className="card-white panel-stretch" aria-labelledby="recent-ai-heading">
          <div className="section-head-row">
            <div>
              <h2 id="recent-ai-heading" className="section-title">
                Recent AI Conversations
              </h2>
              <p className="section-desc">Continue any previous question thread with preserved sources.</p>
            </div>
            <button type="button" className="dedicated-pill-btn" onClick={() => onNavigate('chat')}>
              Open Ask AI
            </button>
          </div>

          {conversations.length > 0 ? (
            <ul className="recent-list" role="list">
              {conversations.slice(0, 6).map((conv) => (
                <li key={conv.id} className="recent-list-row">
                  <div className="recent-row-main">
                    <strong className="recent-doc-title">
                      <MessageSquare size={13} style={{ display: 'inline', marginRight: '6px' }} aria-hidden="true" />
                      {conv.title}
                    </strong>
                    <div className="recent-doc-meta">
                      <span>Updated {formatShortDate(conv.updated_at)}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="dedicated-pill-btn"
                    onClick={() => onOpenConversation(conv.id)}
                  >
                    Reopen
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <div className="empty-state-box">
              <p>No conversations yet. Ask AI any question about uploaded policies, invoices, or agreements.</p>
              <button type="button" className="dedicated-pill-btn primary" onClick={() => onNavigate('chat')}>
                <Sparkles size={13} aria-hidden="true" /> Ask Your First Question
              </button>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
