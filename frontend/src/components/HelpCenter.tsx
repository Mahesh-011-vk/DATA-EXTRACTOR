import { useId, useMemo, useState } from 'react';
import { BookOpen, CheckCircle2, HelpCircle, Search, ShieldCheck, Sparkles } from 'lucide-react';
import {
  CLASSIFICATION_OPTIONS,
  FAQ_ITEMS,
  HELP_ARTICLES,
  NavSection,
  ONBOARDING_STEPS,
  SUGGESTED_ASK_QUESTIONS,
  TROUBLESHOOTING_ITEMS,
} from '../constants/productCopy';
import { EnterpriseDialog } from './EnterpriseUi';

export function OnboardingTourDialog({
  open,
  onClose,
  onComplete,
  onNavigate,
  onOpenUpload,
}: {
  open: boolean;
  onClose: () => void;
  onComplete: () => Promise<void> | void;
  onNavigate: (nav: NavSection) => void;
  onOpenUpload: () => void;
}) {
  const [stepIdx, setStepIdx] = useState(0);
  const current = ONBOARDING_STEPS[stepIdx];

  const handleAction = async () => {
    if (current.step === 1) {
      onClose();
      onNavigate('documents');
      onOpenUpload();
      return;
    }
    if (current.step === 2) {
      onClose();
      onNavigate('dashboard');
      return;
    }
    if (current.step === 3) {
      onClose();
      onNavigate('search');
      return;
    }
    if (current.step === 4) {
      onClose();
      onNavigate('chat');
      return;
    }
    await onComplete();
    setStepIdx(0);
    onClose();
  };

  return (
    <EnterpriseDialog open={open} title="Welcome to extract.ai — Getting Started Tour" onClose={onClose} maxWidth="580px">
      <div className="tour-modal-body">
        <div className="tour-step-pills" aria-label="Onboarding progress">
          {ONBOARDING_STEPS.map((s, idx) => (
            <button
              key={s.step}
              type="button"
              className={`tour-step-dot ${idx === stepIdx ? 'active' : idx < stepIdx ? 'done' : ''}`}
              onClick={() => setStepIdx(idx)}
              aria-label={`Step ${s.step}: ${s.title}`}
              aria-current={idx === stepIdx ? 'step' : undefined}
            >
              Step {s.step}
            </button>
          ))}
        </div>

        <div className="tour-step-card">
          <span className="meta-chip">Step {current.step} of {ONBOARDING_STEPS.length}</span>
          <h2>{current.title}</h2>
          <p>{current.summary}</p>
        </div>

        <div className="tour-footer-bar">
          <button
            type="button"
            className="dedicated-pill-btn"
            onClick={async () => {
              await onComplete();
              onClose();
            }}
          >
            Skip &amp; Don&apos;t Show Automatically
          </button>

          <div className="tour-nav-group">
            <button
              type="button"
              className="dedicated-pill-btn"
              disabled={stepIdx === 0}
              onClick={() => setStepIdx((i) => Math.max(0, i - 1))}
            >
              Previous
            </button>
            {stepIdx < ONBOARDING_STEPS.length - 1 ? (
              <button
                type="button"
                className="action-capsule-black"
                onClick={() => setStepIdx((i) => Math.min(ONBOARDING_STEPS.length - 1, i + 1))}
              >
                Next Step
              </button>
            ) : (
              <button type="button" className="action-capsule-black" onClick={handleAction}>
                <CheckCircle2 size={14} aria-hidden="true" />
                <span>Finish &amp; Save Preference</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </EnterpriseDialog>
  );
}

export function HelpCenter({
  onStartTour,
  onNavigate,
}: {
  onStartTour: () => void;
  onNavigate: (nav: NavSection) => void;
}) {
  const searchId = useId();
  const [query, setQuery] = useState('');

  const cleanQuery = query.trim().toLowerCase();

  const matchingArticles = useMemo(() => {
    if (!cleanQuery) return HELP_ARTICLES;
    return HELP_ARTICLES.filter(
      (a) =>
        a.title.toLowerCase().includes(cleanQuery) ||
        a.body.toLowerCase().includes(cleanQuery) ||
        a.keywords.includes(cleanQuery),
    );
  }, [cleanQuery]);

  const matchingFaqs = useMemo(() => {
    if (!cleanQuery) return FAQ_ITEMS;
    return FAQ_ITEMS.filter(
      (f) => f.q.toLowerCase().includes(cleanQuery) || f.a.toLowerCase().includes(cleanQuery),
    );
  }, [cleanQuery]);

  const matchingTroubles = useMemo(() => {
    if (!cleanQuery) return TROUBLESHOOTING_ITEMS;
    return TROUBLESHOOTING_ITEMS.filter(
      (t) => t.issue.toLowerCase().includes(cleanQuery) || t.resolution.toLowerCase().includes(cleanQuery),
    );
  }, [cleanQuery]);

  return (
    <div className="workspace-stack">
      <section className="dedicated-white-panel" aria-labelledby="help-center-heading">
        <div className="dedicated-view-header">
          <div>
            <h2 id="help-center-heading">Help &amp; Getting Started</h2>
            <p className="rag-subtitle">
              Learn how to upload company documents, search effectively, ask questions, and verify answers.
            </p>
          </div>
          <button type="button" className="action-capsule-black" onClick={onStartTour}>
            <Sparkles size={14} aria-hidden="true" />
            <span>Launch Interactive Guide</span>
          </button>
        </div>

        <search className="library-search-row">
          <label htmlFor={searchId} className="sr-only">
            Search help articles and troubleshooting
          </label>
          <div className="rag-input-with-icon" style={{ maxWidth: '520px' }}>
            <Search size={15} aria-hidden="true" />
            <input
              id={searchId}
              type="search"
              className="rag-text-input"
              placeholder="Search help articles, classification levels, or troubleshooting..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        </search>

        <section aria-labelledby="onboarding-guide-title" className="help-section">
          <h3 id="onboarding-guide-title" className="subhead-md">
            5-Step Workflow for Employees
          </h3>
          <ol className="onboarding-cards-grid">
            {ONBOARDING_STEPS.map((s) => (
              <li key={s.step} className="onboarding-step-card">
                <span className="step-num-pill">Step {s.step}</span>
                <strong>{s.title}</strong>
                <p>{s.summary}</p>
              </li>
            ))}
          </ol>
        </section>

        <div className="help-two-col">
          <section aria-labelledby="help-articles-title" className="help-section">
            <h3 id="help-articles-title" className="subhead-md">
              <BookOpen size={15} aria-hidden="true" /> Feature Guides
            </h3>
            <div className="help-article-list">
              {matchingArticles.length > 0 ? (
                matchingArticles.map((art) => (
                  <article key={art.id} className="help-article-card">
                    <h4>{art.title}</h4>
                    <p>{art.body}</p>
                  </article>
                ))
              ) : (
                <p className="muted-caption">No help articles matched “{query}”.</p>
              )}
            </div>
          </section>

          <section aria-labelledby="help-class-title" className="help-section">
            <h3 id="help-class-title" className="subhead-md">
              <ShieldCheck size={15} aria-hidden="true" /> Understanding Classifications
            </h3>
            <div className="help-article-list">
              {CLASSIFICATION_OPTIONS.map((cls) => (
                <div key={cls.value} className="help-article-card">
                  <h4>{cls.label}</h4>
                  <p>{cls.description}</p>
                </div>
              ))}
            </div>

            <h3 className="subhead-md" style={{ marginTop: '14px' }}>
              Example Questions to Try in Ask AI
            </h3>
            <ul className="example-prompt-list" role="list">
              {SUGGESTED_ASK_QUESTIONS.map((q) => (
                <li key={q}>
                  <button
                    type="button"
                    className="suggestion-chip"
                    onClick={() => onNavigate('chat')}
                  >
                    {q}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        </div>

        <section aria-labelledby="help-faq-title" className="help-section">
          <h3 id="help-faq-title" className="subhead-md">
            <HelpCircle size={15} aria-hidden="true" /> Frequently Asked Questions
          </h3>
          <div className="faq-list">
            {matchingFaqs.map((faq) => (
              <details key={faq.q} className="faq-item">
                <summary>{faq.q}</summary>
                <p>{faq.a}</p>
              </details>
            ))}
          </div>
        </section>

        <section aria-labelledby="help-trouble-title" className="help-section">
          <h3 id="help-trouble-title" className="subhead-md">
            Troubleshooting
          </h3>
          <div className="help-article-list">
            {matchingTroubles.map((item) => (
              <div key={item.issue} className="help-article-card">
                <h4>{item.issue}</h4>
                <p>{item.resolution}</p>
              </div>
            ))}
          </div>
        </section>
      </section>
    </div>
  );
}
