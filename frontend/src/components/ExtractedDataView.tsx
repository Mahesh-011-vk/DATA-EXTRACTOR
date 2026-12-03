import { KeyboardEvent, useId, useMemo, useState } from 'react';
import {
  Calendar,
  Check,
  Copy,
  DollarSign,
  Download,
  ExternalLink,
  FileText,
  Globe,
  Hash,
  Heading,
  Info,
  Mail,
  MapPin,
  Phone,
  Search,
  User,
} from 'lucide-react';
import { DocumentRecord, getDocumentDownloadUrl } from '../api/client';
import { formatBytes } from '../constants/productCopy';
import { buildSafeCsvContent, triggerBlobDownload } from '../utils/export';
import { sanitizeSafeHttpUrl } from '../utils/url';
import { WhatIsThisHelp } from './EnterpriseUi';

const EMPTY_LIST: string[] = [];

export function ExtractedDataView({
  documents,
  selectedDoc,
  onSelectDocument,
  onOpenUpload,
}: {
  documents: DocumentRecord[];
  selectedDoc: DocumentRecord | null;
  onSelectDocument: (docId: string) => Promise<void>;
  onOpenUpload: () => void;
}) {
  const docSelectId = useId();
  const fieldSearchId = useId();
  const textSearchId = useId();
  const structuredTabId = useId();
  const textTabId = useId();
  const structuredPanelId = useId();
  const textPanelId = useId();

  const [activeTab, setActiveTab] = useState<'structured' | 'text'>('structured');
  const [fieldFilter, setFieldFilter] = useState('');
  const [textFilter, setTextFilter] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const activeDocs = documents.filter((d) => d.status === 'active');
  const fields = selectedDoc?.fields;
  const isQuarantined = selectedDoc?.status === 'quarantined';

  const copyValue = async (value: string, key: string) => {
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = value;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    setCopiedKey(key);
    window.setTimeout(() => setCopiedKey(null), 1600);
  };

  const handleTabKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault();
      setActiveTab((prev) => (prev === 'structured' ? 'text' : 'structured'));
    }
  };

  const filteredData = useMemo(() => {
    if (!fields) return null;
    const q = fieldFilter.trim().toLowerCase();
    const keep = (arr?: string[]) =>
      (arr || EMPTY_LIST).filter((item) => (!q ? true : item.toLowerCase().includes(q)));

    return {
      names: keep(fields.names),
      emails: keep(fields.emails),
      phone_numbers: keep(fields.phone_numbers),
      addresses: keep(fields.addresses),
      dates: keep(fields.dates),
      currency_values: keep(fields.currency_values),
      identifiers: keep(fields.identifiers),
      possible_headings: keep(fields.possible_headings),
      urls: keep(fields.urls)
        .map(sanitizeSafeHttpUrl)
        .filter((u): u is string => u !== null),
    };
  }, [fields, fieldFilter]);

  const filteredLines = useMemo(() => {
    const raw = selectedDoc?.text || '';
    if (!raw) return { lines: [] as string[], matchedCount: 0, totalLines: 0 };
    const allLines = raw.split('\n');
    const q = textFilter.trim().toLowerCase();
    if (!q) return { lines: allLines, matchedCount: allLines.length, totalLines: allLines.length };
    const matched = allLines.filter((line) => line.toLowerCase().includes(q));
    return { lines: matched, matchedCount: matched.length, totalLines: allLines.length };
  }, [selectedDoc?.text, textFilter]);

  const exportCsv = () => {
    if (!selectedDoc || !fields) return;
    const csvContent = buildSafeCsvContent([
      ['filename', selectedDoc.original_filename],
      ['extraction_method', selectedDoc.current_version?.extraction_method || 'Document Parser'],
      ['word_count', fields.word_count],
      ['line_count', fields.line_count],
      ['names', (fields.names || []).join('; ')],
      ['emails', fields.emails.join('; ')],
      ['phone_numbers', fields.phone_numbers.join('; ')],
      ['addresses', (fields.addresses || []).join('; ')],
      ['dates', fields.dates.join('; ')],
      ['currency_values', fields.currency_values.join('; ')],
      ['identifiers', (fields.identifiers || []).join('; ')],
      ['urls', fields.urls.join('; ')],
      ['possible_headings', fields.possible_headings.join('; ')],
    ]);
    triggerBlobDownload(
      new Blob([`\ufeff${csvContent}`], { type: 'text/csv;charset=utf-8' }),
      `${selectedDoc.original_filename}-fields.csv`,
    );
  };

  const exportJson = () => {
    if (!selectedDoc) return;
    const payload = {
      id: selectedDoc.id,
      filename: selectedDoc.original_filename,
      classification_level: selectedDoc.classification_level,
      category: selectedDoc.category || null,
      extraction_method: selectedDoc.current_version?.extraction_method || null,
      fields: selectedDoc.fields || null,
      text: selectedDoc.text || null,
    };
    triggerBlobDownload(
      new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }),
      `${selectedDoc.original_filename}-data.json`,
    );
  };

  const exportTxt = () => {
    if (!selectedDoc?.text) return;
    triggerBlobDownload(
      new Blob([selectedDoc.text], { type: 'text/plain;charset=utf-8' }),
      `${selectedDoc.original_filename.replace(/\.[^/.]+$/, '')}-extracted.txt`,
    );
  };

  return (
    <div className="workspace-stack">
      <section className="dedicated-white-panel" aria-labelledby="extracted-data-heading">
        <div className="dedicated-view-header">
          <div>
            <h2 id="extracted-data-heading">Extracted Data</h2>
            <p className="rag-subtitle">
              Supporting utility for inspecting structured facts, reviewing OCR text, and downloading CSV, JSON, or TXT exports.
            </p>
          </div>
          <div className="dedicated-toolbar-actions">
            <WhatIsThisHelp
              title="About Structured Information & Text Reading"
              summary="Structured Information lists contacts, amounts, dates, addresses, headings, and codes automatically detected in your file. Extracted Text shows the full readable text including pages converted by OCR."
            />
            {activeDocs.length > 0 && (
              <div className="inline-select-pair">
                <label htmlFor={docSelectId}>Source Document</label>
                <select
                  id={docSelectId}
                  className="ent-select"
                  value={selectedDoc?.id || ''}
                  onChange={(e) => {
                    if (e.target.value) void onSelectDocument(e.target.value);
                  }}
                >
                  {activeDocs.map((doc) => (
                    <option key={doc.id} value={doc.id}>
                      {doc.original_filename}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </div>

        {!selectedDoc ? (
          <div className="empty-state-box">
            <p>Select or upload a document to inspect extracted fields and text.</p>
            <button type="button" className="action-capsule-black" onClick={onOpenUpload}>
              Upload Documents
            </button>
          </div>
        ) : (
          <>
            <div className="extracted-tabs-bar">
              <div role="tablist" aria-label="Extracted Data Views" className="ent-tablist">
                <button
                  id={structuredTabId}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'structured'}
                  aria-controls={structuredPanelId}
                  className={`ent-tab-btn ${activeTab === 'structured' ? 'active' : ''}`}
                  onClick={() => setActiveTab('structured')}
                  onKeyDown={handleTabKeyDown}
                >
                  Structured Information
                </button>
                <button
                  id={textTabId}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'text'}
                  aria-controls={textPanelId}
                  className={`ent-tab-btn ${activeTab === 'text' ? 'active' : ''}`}
                  onClick={() => setActiveTab('text')}
                  onKeyDown={handleTabKeyDown}
                >
                  Extracted Text
                </button>
              </div>

              {selectedDoc.status === 'active' && (
                <div className="dedicated-toolbar-actions">
                  <button type="button" className="dedicated-pill-btn" onClick={exportCsv}>
                    <Download size={13} aria-hidden="true" /> Export CSV
                  </button>
                  <button type="button" className="dedicated-pill-btn" onClick={exportJson}>
                    <Download size={13} aria-hidden="true" /> Export JSON
                  </button>
                  {selectedDoc.text && (
                    <button type="button" className="dedicated-pill-btn" onClick={exportTxt}>
                      <Download size={13} aria-hidden="true" /> Download TXT
                    </button>
                  )}
                  <a
                    className="dedicated-pill-btn"
                    href={getDocumentDownloadUrl(selectedDoc.id)}
                    style={{ textDecoration: 'none' }}
                  >
                    <ExternalLink size={13} aria-hidden="true" /> Original File
                  </a>
                </div>
              )}
            </div>

            {isQuarantined ? (
              <div className="quarantine-banner" role="status">
                Extracted information is hidden because this document is currently quarantined.
              </div>
            ) : (
              <>
                <div
                  id={structuredPanelId}
                  role="tabpanel"
                  aria-labelledby={structuredTabId}
                  hidden={activeTab !== 'structured'}
                >
                  {activeTab === 'structured' && (
                    <div className="workspace-stack">
                      <div className="extracted-filter-row">
                        <div className="rag-input-with-icon" style={{ maxWidth: '420px' }}>
                          <Search size={15} aria-hidden="true" />
                          <label htmlFor={fieldSearchId} className="sr-only">
                            Filter extracted fields
                          </label>
                          <input
                            id={fieldSearchId}
                            type="search"
                            className="rag-text-input"
                            placeholder="Filter names, emails, amounts, IDs, dates..."
                            value={fieldFilter}
                            onChange={(e) => setFieldFilter(e.target.value)}
                          />
                        </div>
                        <span className="muted-caption">
                          Source: <strong>{selectedDoc.original_filename}</strong> ·{' '}
                          {fields?.word_count?.toLocaleString() ?? 0} words ·{' '}
                          {fields?.line_count?.toLocaleString() ?? 0} lines
                        </span>
                      </div>

                      <div className="fields-chic-grid">
                        {[
                          { key: 'names', label: 'Names & Signatories', icon: <User size={14} aria-hidden="true" />, values: filteredData?.names || [], empty: 'No names detected.' },
                          { key: 'emails', label: 'Contact Emails', icon: <Mail size={14} aria-hidden="true" />, values: filteredData?.emails || [], empty: 'No email addresses detected.' },
                          { key: 'phones', label: 'Phone Numbers', icon: <Phone size={14} aria-hidden="true" />, values: filteredData?.phone_numbers || [], empty: 'No phone numbers detected.' },
                          { key: 'addresses', label: 'Addresses & Locations', icon: <MapPin size={14} aria-hidden="true" />, values: filteredData?.addresses || [], empty: 'No street addresses detected.' },
                          { key: 'dates', label: 'Dates & Deadlines', icon: <Calendar size={14} aria-hidden="true" />, values: filteredData?.dates || [], empty: 'No dates detected.' },
                          { key: 'currency', label: 'Monetary Values', icon: <DollarSign size={14} aria-hidden="true" />, values: filteredData?.currency_values || [], empty: 'No monetary amounts detected.' },
                          { key: 'identifiers', label: 'Document Identifiers', icon: <Hash size={14} aria-hidden="true" />, values: filteredData?.identifiers || [], empty: 'No reference codes detected.' },
                          { key: 'headings', label: 'Document Headings', icon: <Heading size={14} aria-hidden="true" />, values: filteredData?.possible_headings || [], empty: 'No section headings detected.' },
                          { key: 'urls', label: 'Web Links & References', icon: <Globe size={14} aria-hidden="true" />, values: filteredData?.urls || [], empty: 'No web links detected.' },
                        ].map((group) => (
                          <div key={group.key} className="field-chic-card">
                            <div className="field-chic-header">
                              <div className="field-chic-title">
                                {group.icon}
                                <span>{group.label}</span>
                              </div>
                              <span className="field-chic-badge">{group.values.length}</span>
                            </div>
                            <div className="field-chic-items">
                              {group.values.length > 0 ? (
                                group.values.map((val, idx) => (
                                  <div className="field-chic-row" key={`${group.key}-${idx}`}>
                                    <span>{val}</span>
                                    <button
                                      type="button"
                                      className={`field-copy-icon-btn ${copiedKey === `${group.key}-${idx}` ? 'copied' : ''}`}
                                      onClick={() => copyValue(val, `${group.key}-${idx}`)}
                                      aria-label={`Copy ${val}`}
                                    >
                                      {copiedKey === `${group.key}-${idx}` ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
                                    </button>
                                  </div>
                                ))
                              ) : (
                                <span className="muted-caption">{group.empty}</span>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                <div
                  id={textPanelId}
                  role="tabpanel"
                  aria-labelledby={textTabId}
                  hidden={activeTab !== 'text'}
                >
                  {activeTab === 'text' && (
                    <div className="workspace-stack">
                      <div className="info-callout">
                        <Info size={16} aria-hidden="true" />
                        <div>
                          <strong>Readable Document Text &amp; OCR</strong>
                          <p>
                            OCR (Optical Character Recognition) automatically converts scanned PDFs and image uploads into searchable text alongside digital documents.
                          </p>
                        </div>
                      </div>

                      <div className="extracted-filter-row">
                        <div className="rag-input-with-icon" style={{ maxWidth: '420px' }}>
                          <Search size={15} aria-hidden="true" />
                          <label htmlFor={textSearchId} className="sr-only">
                            Search within extracted text
                          </label>
                          <input
                            id={textSearchId}
                            type="search"
                            className="rag-text-input"
                            placeholder="Search lines inside extracted text..."
                            value={textFilter}
                            onChange={(e) => setTextFilter(e.target.value)}
                          />
                        </div>
                        {selectedDoc.text && (
                          <button
                            type="button"
                            className="dedicated-pill-btn"
                            onClick={() => copyValue(selectedDoc.text || '', 'full-text-copy')}
                          >
                            {copiedKey === 'full-text-copy' ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
                            <span>{copiedKey === 'full-text-copy' ? 'Copied All Text' : 'Copy Text'}</span>
                          </button>
                        )}
                      </div>

                      {selectedDoc.text ? (
                        <div className="text-reader-chic">
                          <div className="text-reader-chic-header">
                            <span>
                              <FileText size={12} style={{ display: 'inline', marginRight: '5px' }} aria-hidden="true" />
                              {selectedDoc.original_filename}
                            </span>
                            <span>
                              Pages: {selectedDoc.current_version?.page_count ?? 1} · Size:{' '}
                              {formatBytes(selectedDoc.current_version?.size_bytes ?? 0)}
                            </span>
                            <span>
                              OCR / Reader: {selectedDoc.current_version?.extraction_method || 'Text parser'}
                            </span>
                            <span>
                              {textFilter.trim()
                                ? `${filteredLines.matchedCount} of ${filteredLines.totalLines} lines match`
                                : `${filteredLines.totalLines} lines`}
                            </span>
                          </div>
                          <pre className="text-reader-chic-body" role="region" aria-label="Full extracted text" tabIndex={0}>
                            {filteredLines.lines.length > 0
                              ? filteredLines.lines.join('\n')
                              : 'No lines match your text filter.'}
                          </pre>
                        </div>
                      ) : (
                        <div className="empty-state-box">
                          <p>No readable text is available for this document yet.</p>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            )}
          </>
        )}
      </section>
    </div>
  );
}
