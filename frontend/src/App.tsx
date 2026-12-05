import { FormEvent, useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  Activity,
  BookOpen,
  Check,
  Database,
  FileSpreadsheet,
  FolderOpen,
  LayoutDashboard,
  LoaderCircle,
  Lock,
  LogOut,
  Menu,
  MessageSquare,
  Search,
  Settings,
  ShieldAlert,
  Sparkles,
  UploadCloud,
  X,
} from 'lucide-react';
import {
  ApiError,
  ConversationSummary,
  DepartmentRecord,
  DocumentRecord,
  DocumentStats,
  SystemReadiness,
  UserProfile,
  enterRandomWorkspace,
  fetchCurrentUser,
  fetchDocumentDetail,
  fetchDocumentStats,
  fetchHealthLive,
  fetchSystemReadiness,
  listAccessibleDocuments,
  listConversations,
  listDepartments,
  loginWithPassword,
  logoutSession,
  setUnauthorizedHandler,
  updateUserPreferences,
  uploadEnterpriseDocument,
} from './api/client';
import {
  HealthLabel,
  NavSection,
  deriveSystemHealth,
  formatRoleLabel,
  isAdminRole,
} from './constants/productCopy';
import { AdminConsole } from './components/AdminConsole';
import { AskAiWorkspace } from './components/AskAiWorkspace';
import { DashboardHome } from './components/DashboardHome';
import { DocumentLibrary } from './components/DocumentLibrary';
import { DocumentPreviewDialog } from './components/EnterpriseUi';
import { ExtractedDataView } from './components/ExtractedDataView';
import { FindDocuments } from './components/FindDocuments';
import { HelpCenter, OnboardingTourDialog } from './components/HelpCenter';
import { UploadPanelModal } from './components/UploadPanelModal';

const NAV_TITLES: Record<NavSection, string> = {
  dashboard: 'Dashboard',
  documents: 'My Documents',
  search: 'Find Documents',
  chat: 'Ask AI',
  extracted: 'Extracted Data',
  admin: 'Administration',
  help: 'Help & Getting Started',
};

function healthBadgeTone(status: HealthLabel): string {
  switch (status) {
    case 'Operational':
      return 'online';
    case 'Degraded':
    case 'Not configured':
      return 'degraded';
    default:
      return 'offline';
  }
}

export default function App() {
  const emailInputId = useId();
  const passwordInputId = useId();
  const statusPopoverId = useId();
  const statusRef = useRef<HTMLDivElement>(null);

  const [liveOnline, setLiveOnline] = useState(false);
  const [instantWorkspaceEnabled, setInstantWorkspaceEnabled] = useState(true);
  const [readiness, setReadiness] = useState<SystemReadiness | null>(null);
  const [healthChecked, setHealthChecked] = useState(false);
  const [statusPopoverOpen, setStatusPopoverOpen] = useState(false);

  const [authStatus, setAuthStatus] = useState<'checking' | 'authenticated' | 'unauthenticated'>('checking');
  const [user, setUser] = useState<UserProfile | null>(null);

  // Sign-in form state
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState('');

  // Shared workspace state backed by PostgreSQL APIs
  const [activeNav, setActiveNav] = useState<NavSection>('dashboard');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [stats, setStats] = useState<DocumentStats | null>(null);
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<DocumentRecord | null>(null);
  const [departments, setDepartments] = useState<DepartmentRecord[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [libraryRefreshSignal, setLibraryRefreshSignal] = useState(0);

  // Contextual dialogs & deep-link state
  const [uploadOpen, setUploadOpen] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewDoc, setPreviewDoc] = useState<DocumentRecord | null>(null);
  const [targetConversationId, setTargetConversationId] = useState<string | null>(null);
  const [targetChatScopeDocId, setTargetChatScopeDocId] = useState<string | null>(null);
  const [toastMessage, setToastMessage] = useState('');
  const [workspaceError, setWorkspaceError] = useState('');

  const showToast = useCallback((msg: string) => {
    setToastMessage(msg);
    window.setTimeout(() => {
      setToastMessage((curr) => (curr === msg ? '' : curr));
    }, 3200);
  }, []);

  const refreshSystemHealth = useCallback(async () => {
    const [live, rdy] = await Promise.all([fetchHealthLive(), fetchSystemReadiness()]);
    setLiveOnline(live.ok);
    setInstantWorkspaceEnabled(live.instantWorkspaceEnabled);
    setReadiness(rdy);
    setHealthChecked(true);
  }, []);

  const loadWorkspaceData = useCallback(async (preferDocId?: string) => {
    const [docsRes, statsRes, convsRes, deptsRes] = await Promise.allSettled([
      listAccessibleDocuments({ limit: 50 }),
      fetchDocumentStats(),
      listConversations(),
      listDepartments(),
    ]);

    if (docsRes.status === 'fulfilled') {
      const list = docsRes.value.items;
      setDocuments(list);
      const targetId = preferDocId || list[0]?.id;
      if (targetId) {
        try {
          const detail = await fetchDocumentDetail(targetId);
          setSelectedDoc(detail);
        } catch {
          setSelectedDoc(null);
        }
      } else {
        setSelectedDoc(null);
      }
    }
    if (statsRes.status === 'fulfilled') {
      setStats(statsRes.value);
    }
    if (convsRes.status === 'fulfilled') {
      setConversations(convsRes.value);
    }
    if (deptsRes.status === 'fulfilled') {
      setDepartments(deptsRes.value);
    }
  }, []);

  const handleForcedUnauthenticated = useCallback(() => {
    setUser(null);
    setAuthStatus('unauthenticated');
    setDocuments([]);
    setSelectedDoc(null);
    setStats(null);
    setConversations([]);
    setAuthError('Your session expired. Sign in again to continue.');
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(handleForcedUnauthenticated);
    return () => setUnauthorizedHandler(null);
  }, [handleForcedUnauthenticated]);

  useEffect(() => {
    let active = true;
    (async () => {
      await refreshSystemHealth();
      try {
        const me = await fetchCurrentUser();
        if (!active) return;
        setUser(me);
        setAuthStatus('authenticated');
        await loadWorkspaceData();
      } catch {
        if (!active) return;
        setUser(null);
        setAuthStatus('unauthenticated');
      }
    })();
    return () => {
      active = false;
    };
  }, [loadWorkspaceData, refreshSystemHealth]);

  useEffect(() => {
    if (authStatus !== 'authenticated') {
      document.title = 'Sign In | extract.ai';
      return;
    }
    document.title = `${NAV_TITLES[activeNav]} | extract.ai`;
  }, [authStatus, activeNav]);

  useEffect(() => {
    if (!statusPopoverOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (statusRef.current && !statusRef.current.contains(e.target as Node)) {
        setStatusPopoverOpen(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setStatusPopoverOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onEsc);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onEsc);
    };
  }, [statusPopoverOpen]);

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault();
    setAuthError('');
    setAuthBusy(true);
    try {
      const session = await loginWithPassword(email.trim(), password);
      setPassword('');
      setUser(session.user);
      setAuthStatus('authenticated');
      setActiveNav('dashboard');
      await refreshSystemHealth();
      await loadWorkspaceData();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthError(
          `${err.message} Need instant access? Click Enter Random Workspace below.`,
        );
      } else {
        setAuthError(err instanceof ApiError ? err.message : 'Unable to reach authentication server.');
      }
    } finally {
      setAuthBusy(false);
    }
  };

  const handleRandomWorkspace = async () => {
    setAuthError('');
    setAuthBusy(true);
    try {
      const session = await enterRandomWorkspace();
      setPassword('');
      setUser(session.user);
      setAuthStatus('authenticated');
      setActiveNav('dashboard');
      await refreshSystemHealth();
      await loadWorkspaceData();
      showToast(`Opened ${session.user.organization_name || 'Random Workspace'}`);
    } catch (err) {
      setAuthError(err instanceof ApiError ? err.message : 'Unable to create random workspace.');
    } finally {
      setAuthBusy(false);
    }
  };

  const handleLogout = async () => {
    await logoutSession();
    setUser(null);
    setAuthStatus('unauthenticated');
    setDocuments([]);
    setSelectedDoc(null);
    setStats(null);
    setConversations([]);
    setWorkspaceError('');
  };

  const openDocumentPreview = async (docId: string) => {
    setPreviewOpen(true);
    setPreviewLoading(true);
    setWorkspaceError('');
    try {
      const detail = await fetchDocumentDetail(docId);
      setPreviewDoc(detail);
      setSelectedDoc(detail);
    } catch (err) {
      setPreviewOpen(false);
      setWorkspaceError(err instanceof ApiError ? err.message : 'Unable to open document preview.');
    } finally {
      setPreviewLoading(false);
    }
  };

  const selectDocForExtractedData = async (docId: string) => {
    setWorkspaceError('');
    try {
      const detail = await fetchDocumentDetail(docId);
      setSelectedDoc(detail);
    } catch (err) {
      setWorkspaceError(err instanceof ApiError ? err.message : 'Unable to load document details.');
    }
  };

  const handleSampleLoad = async (name: string, path: string) => {
    setWorkspaceError('');
    try {
      const res = await fetch(path);
      if (!res.ok) throw new Error('Sample file not available.');
      const blob = await res.blob();
      const sampleFile = new File([blob], name, { type: blob.type || 'text/plain' });
      const uploaded = await uploadEnterpriseDocument(sampleFile, 'department', { category: 'Samples' });
      await loadWorkspaceData(uploaded.id);
      setLibraryRefreshSignal((n) => n + 1);
      showToast(`${uploaded.original_filename} uploaded, scanned, and persisted.`);
    } catch (err) {
      setWorkspaceError(err instanceof ApiError ? err.message : 'Could not load sample file.');
    }
  };

  const completeOnboarding = async () => {
    try {
      const updated = await updateUserPreferences({ onboarding_completed: true });
      setUser((prev) => (prev ? { ...prev, preferences: updated.preferences } : prev));
      showToast('Getting started preference saved.');
    } catch {
      // Keep UI responsive even if preference save fails
    }
  };

  const healthSummary = deriveSystemHealth(readiness, liveOnline);
  const statusPillClass = !healthChecked ? 'checking' : healthBadgeTone(healthSummary.overall);
  const statusPillText = !healthChecked ? 'Checking services' : healthSummary.headline;

  if (authStatus === 'checking') {
    return (
      <main className="auth-canvas-shell" aria-live="polite">
        <div className="brand-section" style={{ padding: 0 }}>
          <div className="brand-logo-mark">
            <span>E</span>
          </div>
          <span className="brand-text">extract.ai</span>
        </div>
        <p className="muted-caption">Verifying secure enterprise session…</p>
      </main>
    );
  }

  if (authStatus === 'unauthenticated') {
    return (
      <main className="auth-canvas-shell">
        <div className="auth-top-row">
          <div className="brand-section" style={{ padding: 0 }}>
            <div className="brand-logo-mark">
              <span>E</span>
            </div>
            <span className="brand-text">extract.ai</span>
          </div>
          <div className="status-capsule-white" title="Server status">
            <span className={`status-dot ${liveOnline ? 'online' : !healthChecked ? 'checking' : 'offline'}`} />
            <span>{liveOnline ? 'API Online' : !healthChecked ? 'Checking' : 'API Offline'}</span>
          </div>
        </div>

        <div>
          <h1 className="dashboard-heading" style={{ fontSize: '24px' }}>
            Enterprise Sign In
          </h1>
          <p className="auth-subtitle">
            Sign in with your organization email to upload documents, search records, and ask AI grounded questions.
          </p>
        </div>

        {authError && (
          <div className="error-banner" role="alert">
            <ShieldAlert size={15} aria-hidden="true" />
            <span>{authError}</span>
          </div>
        )}

        <form className="auth-form" onSubmit={handleLogin} aria-label="Enterprise sign in">
          <div className="auth-field">
            <label htmlFor={emailInputId}>Work Email</label>
            <input
              id={emailInputId}
              name="email"
              type="email"
              className="auth-input"
              autoComplete="username"
              spellCheck={false}
              enterKeyHint="next"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          <div className="auth-field">
            <label htmlFor={passwordInputId}>Password</label>
            <div className="auth-input-row">
              <input
                id={passwordInputId}
                name="password"
                type={showPassword ? 'text' : 'password'}
                className="auth-input"
                style={{ paddingRight: '72px' }}
                autoComplete="current-password"
                enterKeyHint="done"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
              <button
                type="button"
                className="auth-toggle-btn"
                aria-pressed={showPassword}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                onClick={() => setShowPassword((prev) => !prev)}
              >
                {showPassword ? 'Hide' : 'Show'}
              </button>
            </div>
          </div>

          <button type="submit" className="auth-submit-btn" disabled={authBusy}>
            {authBusy ? <LoaderCircle className="spin" size={16} aria-hidden="true" /> : <Lock size={15} aria-hidden="true" />}
            <span>{authBusy ? 'Signing In…' : 'Sign In'}</span>
          </button>
        </form>

        {instantWorkspaceEnabled && (
          <div className="auth-instant-box">
            <div className="auth-divider" aria-hidden="true">
              <span>or</span>
            </div>
            <button
              type="button"
              className="auth-workspace-btn"
              disabled={authBusy}
              onClick={handleRandomWorkspace}
            >
              {authBusy ? (
                <LoaderCircle className="spin" size={16} aria-hidden="true" />
              ) : (
                <Sparkles size={15} aria-hidden="true" />
              )}
              <span>Enter Random Workspace</span>
            </button>
            <p className="auth-workspace-hint">
              Instant isolated workspace — no email or password needed.
            </p>
          </div>
        )}
      </main>
    );
  }

  const navItems: { id: NavSection; label: string; icon: React.ReactNode; badge?: string | number; supportingStart?: boolean }[] = [
    { id: 'dashboard', label: 'Dashboard', icon: <LayoutDashboard size={17} aria-hidden="true" /> },
    {
      id: 'documents',
      label: 'My Documents',
      icon: <FolderOpen size={17} aria-hidden="true" />,
      badge: stats?.total_accessible ?? (documents.length > 0 ? documents.length : undefined),
    },
    { id: 'search', label: 'Find Documents', icon: <Search size={17} aria-hidden="true" /> },
    { id: 'chat', label: 'Ask AI', icon: <MessageSquare size={17} aria-hidden="true" /> },
    { id: 'extracted', label: 'Extracted Data', icon: <FileSpreadsheet size={17} aria-hidden="true" />, supportingStart: true },
    ...(isAdminRole(user?.role)
      ? [{ id: 'admin' as NavSection, label: 'Administration', icon: <Settings size={17} aria-hidden="true" /> }]
      : []),
    { id: 'help', label: 'Help & Getting Started', icon: <BookOpen size={17} aria-hidden="true" /> },
  ];

  const navigateTo = (section: NavSection) => {
    setActiveNav(section);
    setMobileMenuOpen(false);
    setWorkspaceError('');
  };

  return (
    <>
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <div className="enterprise-shell">
        <aside className={`enterprise-sidebar ${mobileMenuOpen ? 'mobile-open' : ''}`}>
          <div>
            <div className="sidebar-brand-row">
              <div className="brand-section" style={{ padding: '4px 6px' }}>
                <div className="brand-logo-mark">
                  <span>E</span>
                </div>
                <span className="brand-text">extract.ai</span>
              </div>
              <button
                type="button"
                className="mobile-nav-toggle"
                aria-expanded={mobileMenuOpen}
                aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
                onClick={() => setMobileMenuOpen((v) => !v)}
              >
                {mobileMenuOpen ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
              </button>
            </div>

            <nav className="sidebar-nav" aria-label="Workspace">
              {navItems.map((item) => (
                <div key={item.id}>
                  {item.supportingStart && (
                    <div className="sidebar-section-divider">
                      <span>Supporting Tools</span>
                    </div>
                  )}
                  <button
                    type="button"
                    className={`sidebar-btn ${activeNav === item.id ? 'active' : ''}`}
                    aria-current={activeNav === item.id ? 'page' : undefined}
                    onClick={() => navigateTo(item.id)}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                    {item.badge !== undefined && <span className="sidebar-count-badge">{item.badge}</span>}
                  </button>
                </div>
              ))}
            </nav>
          </div>

          <div className="sidebar-footer">
            <div className="storage-status-card">
              <strong>
                <Database size={13} aria-hidden="true" /> {user?.full_name}
              </strong>
              <small>{formatRoleLabel(user?.role)}</small>
              <small>
                {user?.organization_name || 'Organization'}
                {user?.department_name ? ` · ${user.department_name}` : ''}
              </small>
            </div>
            <button type="button" className="sidebar-btn" onClick={handleLogout}>
              <LogOut size={15} aria-hidden="true" />
              <span>Sign Out</span>
            </button>
          </div>
        </aside>

        <main id="main-content" tabIndex={-1} className="main-dashboard">
          <header className="top-nav-bar">
            <div className="top-nav-title-group">
              <h1 className="dashboard-heading">{NAV_TITLES[activeNav]}</h1>
            </div>

            <div className="top-nav-actions">
              {user?.role !== 'read_only_auditor' && (
                <button
                  type="button"
                  className="action-capsule-black"
                  onClick={() => setUploadOpen(true)}
                >
                  <UploadCloud size={15} aria-hidden="true" />
                  <span>Upload Documents</span>
                </button>
              )}

              <div className="health-popover-wrap" ref={statusRef}>
                <button
                  type="button"
                  className="status-capsule-white"
                  aria-expanded={statusPopoverOpen}
                  aria-controls={statusPopoverId}
                  onClick={() => {
                    void refreshSystemHealth();
                    setStatusPopoverOpen((o) => !o);
                  }}
                >
                  <span className={`status-dot ${statusPillClass}`} />
                  <span>{statusPillText}</span>
                </button>

                {statusPopoverOpen && (
                  <div id={statusPopoverId} className="health-popover-panel" role="region" aria-label="Service health status">
                    <div className="health-popover-head">
                      <strong>Platform Service Health</strong>
                      <Activity size={14} aria-hidden="true" />
                    </div>
                    <ul className="health-popover-list" role="list">
                      {healthSummary.items.map((item) => (
                        <li key={item.id} className="health-popover-row">
                          <span>{item.label}</span>
                          <span className={`ent-status-pill ent-tone-${
                            item.status === 'Operational'
                              ? 'success'
                              : item.status === 'Degraded'
                              ? 'warning'
                              : item.status === 'Unavailable'
                              ? 'danger'
                              : 'neutral'
                          }`}>
                            {item.status}
                          </span>
                        </li>
                      ))}
                    </ul>
                    {isAdminRole(user?.role) && (
                      <button
                        type="button"
                        className="dedicated-pill-btn primary"
                        style={{ width: '100%', justifyContent: 'center' }}
                        onClick={() => {
                          setStatusPopoverOpen(false);
                          navigateTo('admin');
                        }}
                      >
                        Open System Health Console
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>
          </header>

          {workspaceError && (
            <div className="error-banner" role="alert">
              <span>{workspaceError}</span>
              <button
                type="button"
                className="icon-clear-btn"
                aria-label="Dismiss error"
                onClick={() => setWorkspaceError('')}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          )}

          {toastMessage && (
            <div className="success-banner" role="status">
              <Check size={14} aria-hidden="true" />
              <span>{toastMessage}</span>
            </div>
          )}

          {activeNav === 'dashboard' && user && (
            <DashboardHome
              user={user}
              stats={stats}
              recentDocuments={documents}
              conversations={conversations}
              onNavigate={navigateTo}
              onOpenUpload={() => setUploadOpen(true)}
              onPreviewDocument={openDocumentPreview}
              onOpenConversation={(convId) => {
                setTargetConversationId(convId);
                navigateTo('chat');
              }}
              onOpenTour={() => setTourOpen(true)}
              onLoadSample={handleSampleLoad}
            />
          )}

          {activeNav === 'documents' && user && (
            <DocumentLibrary
              user={user}
              departments={departments}
              refreshSignal={libraryRefreshSignal}
              onOpenUpload={() => setUploadOpen(true)}
              onPreviewDocument={openDocumentPreview}
              onOpenExtractedData={async (doc) => {
                await selectDocForExtractedData(doc.id);
                navigateTo('extracted');
              }}
              onDocumentsMutated={async () => {
                await loadWorkspaceData();
              }}
            />
          )}

          {activeNav === 'search' && user && (
            <FindDocuments
              user={user}
              documents={documents}
              departments={departments}
              onPreviewDocument={openDocumentPreview}
            />
          )}

          {activeNav === 'chat' && user && (
            <AskAiWorkspace
              user={user}
              documents={documents}
              initialConversationId={targetConversationId}
              initialScopeDocumentId={targetChatScopeDocId}
              onPreviewDocument={openDocumentPreview}
              onConversationsChanged={async () => {
                try {
                  const list = await listConversations();
                  setConversations(list);
                } catch {
                  // Ignore background refresh failure
                }
              }}
            />
          )}

          {activeNav === 'extracted' && (
            <ExtractedDataView
              documents={documents}
              selectedDoc={selectedDoc}
              onSelectDocument={selectDocForExtractedData}
              onOpenUpload={() => setUploadOpen(true)}
            />
          )}

          {activeNav === 'admin' && user && (
            <AdminConsole
              user={user}
              liveApiOnline={liveOnline}
              initialReadiness={readiness}
              onReadinessUpdated={(r) => setReadiness(r)}
              onDepartmentsUpdated={async () => {
                await loadWorkspaceData();
              }}
            />
          )}

          {activeNav === 'help' && (
            <HelpCenter
              onStartTour={() => setTourOpen(true)}
              onNavigate={navigateTo}
            />
          )}
        </main>
      </div>

      <UploadPanelModal
        open={uploadOpen}
        departments={departments}
        defaultClassification={user?.preferences?.default_classification || 'department'}
        defaultDepartmentId={user?.department_id}
        onClose={() => setUploadOpen(false)}
        onUploaded={async (doc) => {
          await loadWorkspaceData(doc.id);
          setLibraryRefreshSignal((n) => n + 1);
          if (doc.status !== 'quarantined') {
            showToast('Document verified and saved to your workspace.');
          }
        }}
      />

      <DocumentPreviewDialog
        doc={previewDoc}
        open={previewOpen}
        loading={previewLoading}
        onClose={() => setPreviewOpen(false)}
        onOpenExtractedData={async (doc) => {
          await selectDocForExtractedData(doc.id);
          navigateTo('extracted');
        }}
        onAskAboutDocument={(doc) => {
          setTargetChatScopeDocId(doc.id);
          setTargetConversationId(null);
          navigateTo('chat');
        }}
      />

      <OnboardingTourDialog
        open={tourOpen}
        onClose={() => setTourOpen(false)}
        onComplete={completeOnboarding}
        onNavigate={navigateTo}
        onOpenUpload={() => setUploadOpen(true)}
      />
    </>
  );
}
