import { FormEvent, KeyboardEvent, useCallback, useEffect, useId, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  Download,
  ExternalLink,
  LoaderCircle,
  Lock,
  MessageSquare,
  Plus,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react';
import {
  ApiError,
  ChatMessageRecord,
  ConversationSummary,
  DocumentRecord,
  RagCitation,
  SearchMode,
  UserProfile,
  askRagChat,
  deleteConversation,
  fetchConversation,
  getDocumentDownloadUrl,
  listConversations,
} from '../api/client';
import {
  SEARCH_MODE_META,
  SUGGESTED_ASK_QUESTIONS,
  formatLocationLabel,
  isAdminRole,
} from '../constants/productCopy';
import { WhatIsThisHelp } from './EnterpriseUi';

export function AskAiWorkspace({
  user,
  documents,
  initialConversationId,
  initialScopeDocumentId,
  onPreviewDocument,
  onConversationsChanged,
}: {
  user: UserProfile;
  documents: DocumentRecord[];
  initialConversationId: string | null;
  initialScopeDocumentId: string | null;
  onPreviewDocument: (docId: string) => Promise<void>;
  onConversationsChanged: () => Promise<void> | void;
}) {
  const questionId = useId();
  const modeId = useId();
  const scopeId = useId();

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(initialConversationId);
  const [messages, setMessages] = useState<ChatMessageRecord[]>([]);
  const [question, setQuestion] = useState('');
  const [mode, setMode] = useState<SearchMode>('hybrid');
  const [scopeDocId, setScopeDocId] = useState(initialScopeDocumentId || '');
  const [compareDocIds, setCompareDocIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [loadingConv, setLoadingConv] = useState(false);
  const [error, setError] = useState('');

  const activeDocs = documents.filter((d) => d.status === 'active');
  const showTechMeta = isAdminRole(user.role);

  const refreshConversations = useCallback(async () => {
    try {
      const items = await listConversations();
      setConversations(items);
    } catch {
      // Keep UI interactive if conversation list temporarily fails
    }
  }, []);

  const openConversation = useCallback(async (convId: string) => {
    setLoadingConv(true);
    setError('');
    try {
      const detail = await fetchConversation(convId);
      setActiveConversationId(detail.id);
      setMessages(detail.messages);
      const scopedIds = detail.scope_document_ids || [];
      if (scopedIds.length === 1) {
        setScopeDocId(scopedIds[0]);
        setCompareDocIds([]);
      } else if (scopedIds.length > 1) {
        setScopeDocId('');
        setCompareDocIds(scopedIds);
      } else {
        setScopeDocId('');
        setCompareDocIds([]);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load conversation thread.');
    } finally {
      setLoadingConv(false);
    }
  }, []);

  useEffect(() => {
    void refreshConversations();
  }, [refreshConversations]);

  useEffect(() => {
    if (initialConversationId) {
      void openConversation(initialConversationId);
    }
  }, [initialConversationId, openConversation]);

  useEffect(() => {
    if (initialScopeDocumentId) {
      setScopeDocId(initialScopeDocumentId);
      setCompareDocIds([]);
    }
  }, [initialScopeDocumentId]);

  const toggleCompareDoc = (docId: string) => {
    setScopeDocId('');
    setCompareDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    );
  };

  const startNewConversation = () => {
    setActiveConversationId(null);
    setMessages([]);
    setError('');
  };

  const handleDeleteConversation = async (convId: string) => {
    setError('');
    try {
      await deleteConversation(convId);
      setConversations((prev) => prev.filter((c) => c.id !== convId));
      if (activeConversationId === convId) {
        setActiveConversationId(null);
        setMessages([]);
      }
      await onConversationsChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not delete conversation.');
    }
  };

  const sendQuestion = async (rawText: string) => {
    const cleaned = rawText.trim();
    if (!cleaned || busy) return;

    setBusy(true);
    setError('');
    const optimisticId = `pending-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        role: 'user',
        content: cleaned,
        citations: [],
        retrieval_metadata: {},
        model_used: null,
        latency_ms: null,
        created_at: new Date().toISOString(),
      },
    ]);
    setQuestion('');

    try {
      const effectiveDocIds =
        compareDocIds.length > 0
          ? compareDocIds
          : scopeDocId
          ? [scopeDocId]
          : undefined;
      const res = await askRagChat({
        question: cleaned,
        conversation_id: activeConversationId,
        mode,
        filters: effectiveDocIds ? { document_ids: effectiveDocIds } : undefined,
      });
      setActiveConversationId(res.conversation_id);
      setMessages((prev) => [
        ...prev,
        {
          id: res.message_id,
          role: 'assistant',
          content: res.answer,
          citations: res.citations,
          retrieval_metadata: {
            ...res.retrieval_metadata,
            grounded: res.grounded,
            confidence: res.confidence,
            conflicts_detected: res.conflicts_detected,
          },
          model_used: res.model_used,
          latency_ms: res.latency_ms,
          created_at: new Date().toISOString(),
        },
      ]);
      await refreshConversations();
      await onConversationsChanged();
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      setQuestion(cleaned);
      setError(err instanceof ApiError ? err.message : 'Unable to generate an answer right now.');
    } finally {
      setBusy(false);
    }
  };

  const submitQuestion = (e: FormEvent) => {
    e.preventDefault();
    void sendQuestion(question);
  };

  const handleTextareaKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      if (event.nativeEvent.isComposing || event.keyCode === 229) return;
      void sendQuestion(question);
    }
  };

  return (
    <section className="dedicated-white-panel rag-chat-shell" aria-label="Ask AI Document Assistant">
      <aside className="rag-conv-sidebar" aria-label="Conversation history">
        <div className="rag-conv-header">
          <h2>Conversations</h2>
          <button type="button" className="dedicated-pill-btn primary" onClick={startNewConversation}>
            <Plus size={12} aria-hidden="true" /> New
          </button>
        </div>

        {conversations.length === 0 ? (
          <p className="rag-conv-empty">Your saved Q&amp;A threads appear here so you can return later.</p>
        ) : (
          <ul className="rag-conv-list" role="list">
            {conversations.map((conv) => (
              <li
                key={conv.id}
                className={`rag-conv-item ${activeConversationId === conv.id ? 'active' : ''}`}
              >
                <button
                  type="button"
                  className="rag-conv-select-btn"
                  onClick={() => openConversation(conv.id)}
                >
                  <MessageSquare size={13} aria-hidden="true" />
                  <span>{conv.title}</span>
                </button>
                <button
                  type="button"
                  className="saved-delete-btn"
                  onClick={() => handleDeleteConversation(conv.id)}
                  aria-label={`Delete conversation ${conv.title}`}
                >
                  <Trash2 size={13} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>

      <div className="rag-chat-main">
        <div className="chat-top-toolbar">
          <div className="chat-scope-inline">
            <label htmlFor={scopeId}>Focus On</label>
            <select
              id={scopeId}
              className="ent-select"
              value={compareDocIds.length > 0 ? '__compare__' : scopeDocId}
              onChange={(e) => {
                if (e.target.value !== '__compare__') {
                  setCompareDocIds([]);
                  setScopeDocId(e.target.value);
                }
              }}
            >
              <option value="">All accessible company documents ({activeDocs.length})</option>
              {compareDocIds.length > 0 && (
                <option value="__compare__">
                  Comparing {compareDocIds.length} selected documents
                </option>
              )}
              {activeDocs.map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.original_filename}
                </option>
              ))}
            </select>
          </div>

          <div className="chat-right-tools">
            <details className="compact-details">
              <summary className="compact-details-btn">
                <span>Search Options</span>
                <ChevronDown size={13} aria-hidden="true" />
              </summary>
              <div className="compact-details-popover">
                <label htmlFor={modeId}>Matching Mode</label>
                <select
                  id={modeId}
                  className="ent-select"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as SearchMode)}
                >
                  {SEARCH_MODE_META.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
                {activeDocs.length > 1 && (
                  <div className="compare-picker-section">
                    <span className="compare-picker-title">Compare Specific Files</span>
                    <div className="compare-picker-list">
                      {activeDocs.map((doc) => (
                        <label key={doc.id} className="compare-picker-item">
                          <input
                            type="checkbox"
                            checked={compareDocIds.includes(doc.id)}
                            onChange={() => toggleCompareDoc(doc.id)}
                          />
                          <span>{doc.original_filename}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            </details>

            <WhatIsThisHelp
              title="How Ask AI answers safely"
              summary="Every answer uses only passages from documents you are allowed to read, includes clickable source references, flags conflicting documents, and refuses to guess if proof is missing."
            />
          </div>
        </div>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
          </div>
        )}

        <div className="rag-chat-thread" aria-live="polite">
          {loadingConv && (
            <div className="rag-loading-inline">
              <LoaderCircle size={15} className="spin" aria-hidden="true" />
              <span>Loading conversation…</span>
            </div>
          )}

          {!loadingConv && messages.length === 0 && (
            <div className="ask-empty-hero">
              <Sparkles size={24} aria-hidden="true" />
              <h2>Ask questions about your company&apos;s documents.</h2>
              <p>
                Ask a question below or pick a starter prompt. Answers include page references so you can verify the source with one click.
              </p>
              <div className="suggestion-chips-wrap centered">
                {SUGGESTED_ASK_QUESTIONS.map((promptText) => (
                  <button
                    key={promptText}
                    type="button"
                    className="suggestion-chip"
                    onClick={() => setQuestion(promptText)}
                  >
                    {promptText}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg) => {
            const isAssistant = msg.role === 'assistant';
            const meta = msg.retrieval_metadata || {};
            const grounded = meta.grounded !== false && msg.citations.length > 0;
            const confidence = typeof meta.confidence === 'string' ? meta.confidence : 'medium';
            const conflicts = Array.isArray(meta.conflicts_detected)
              ? (meta.conflicts_detected as string[]).filter(Boolean)
              : [];

            return (
              <article key={msg.id} className={`rag-msg-card ${isAssistant ? 'assistant' : 'user'}`}>
                <div className="rag-msg-header">
                  <strong>{isAssistant ? 'extract.ai Assistant' : 'You'}</strong>
                  {isAssistant && (
                    <span className={`rag-grounding-pill ${grounded ? 'grounded' : 'insufficient'}`}>
                      {grounded ? <ShieldCheck size={12} aria-hidden="true" /> : <AlertTriangle size={12} aria-hidden="true" />}
                      {grounded ? `Verified Answer · ${confidence} confidence` : 'Insufficient Evidence'}
                    </span>
                  )}
                </div>

                {isAssistant && conflicts.length > 0 && (
                  <div className="rag-conflict-banner" role="status">
                    <AlertTriangle size={15} aria-hidden="true" />
                    <div>
                      <strong>Discrepancy Warning Across Documents:</strong> {conflicts.join(' | ')}
                    </div>
                  </div>
                )}

                <p className="rag-msg-body">{msg.content}</p>

                {isAssistant && msg.citations.length > 0 && (
                  <div className="rag-citations-block">
                    <h4>Supporting Documents ({msg.citations.length})</h4>
                    <div className="rag-citations-grid">
                      {msg.citations.map((cit: RagCitation, idx: number) =>
                        cit.accessible && cit.document_id ? (
                          <div key={`${msg.id}-cit-${idx}`} className="rag-citation-card-wrap">
                            <button
                              type="button"
                              className="rag-citation-card"
                              onClick={() => onPreviewDocument(cit.document_id!)}
                            >
                              <div className="rag-cit-top">
                                <span className="rag-cit-num">[{idx + 1}]</span>
                                <strong>{cit.filename}</strong>
                                <span className="rag-cit-loc">
                                  {cit.version_number ? `v${cit.version_number} · ` : ''}
                                  {formatLocationLabel(cit)}
                                </span>
                              </div>
                              <span className="rag-cit-snippet">{cit.snippet}</span>
                              <span className="cit-open-hint">
                                <ExternalLink size={11} aria-hidden="true" /> Preview source passage
                              </span>
                            </button>
                            <a
                              className="cit-download-original"
                              href={getDocumentDownloadUrl(cit.document_id)}
                            >
                              <Download size={11} aria-hidden="true" /> Open original file
                            </a>
                          </div>
                        ) : (
                          <div key={`${msg.id}-cit-${idx}`} className="rag-citation-card revoked">
                            <div className="rag-cit-top">
                              <Lock size={12} aria-hidden="true" />
                              <strong>{cit.filename}</strong>
                            </div>
                            <span className="rag-cit-snippet">{cit.snippet}</span>
                          </div>
                        ),
                      )}
                    </div>
                  </div>
                )}

                {isAssistant && showTechMeta && (msg.model_used || msg.latency_ms !== null) && (
                  <div className="rag-msg-footer">
                    {msg.model_used && <span>Model: {msg.model_used}</span>}
                    {msg.latency_ms !== null && <span>Response time: {msg.latency_ms} ms</span>}
                  </div>
                )}
              </article>
            );
          })}

          {busy && (
            <div className="rag-loading-inline">
              <LoaderCircle size={15} className="spin" aria-hidden="true" />
              <span>Searching your authorized documents and verifying citations…</span>
            </div>
          )}
        </div>

        <form className="rag-chat-composer" onSubmit={submitQuestion}>
          <label htmlFor={questionId} className="sr-only">
            Ask a question about company documents
          </label>
          <textarea
            id={questionId}
            className="rag-chat-textarea"
            rows={2}
            placeholder="Ask a question across your company's documents (Enter to send, Shift+Enter for new line)..."
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={handleTextareaKeyDown}
            disabled={busy}
          />
          <button type="submit" className="action-capsule-black" disabled={busy || !question.trim()}>
            {busy ? <LoaderCircle size={14} className="spin" aria-hidden="true" /> : <Send size={14} aria-hidden="true" />}
            <span>Ask AI</span>
          </button>
        </form>
      </div>
    </section>
  );
}
