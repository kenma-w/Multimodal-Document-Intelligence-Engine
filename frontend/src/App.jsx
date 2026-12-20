import React, { useCallback, useEffect, useRef, useState } from 'react';
import { processing, request, status } from './api.js';

function CellTable({ cells }) {
  const rows = new Map();
  for (const cell of cells) {
    if (!rows.has(cell.row)) rows.set(cell.row, []);
    if (!rows.get(cell.row).some(c => c.col === cell.col)) rows.get(cell.row).push(cell);
  }
  return <div className="table-scroll"><table><caption>Supporting table cells</caption><tbody>
    {[...rows].sort((a, b) => a[0] - b[0]).map(([row, cols]) => <tr key={row}>
      {cols.sort((a, b) => a.col - b.col).map(cell => {
        const Tag = cell.column_header || cell.row_header ? 'th' : 'td';
        return <Tag key={cell.col} rowSpan={cell.row_span || 1} colSpan={cell.col_span || 1}>
          {cell.text || '—'}
        </Tag>;
      })}
    </tr>)}
  </tbody></table></div>;
}

function Evidence({ item, onSource }) {
  return <div className="evidence-item">
    <button className="source" onClick={() => onSource(item)}>
      Page {item.page} <span>{item.type}{item.reference ? ` · ${item.reference}` : ''}</span>
    </button>
    <p className="excerpt">{item.content}</p>
    {item.cells?.length > 0 && <CellTable cells={item.cells} />}
    {['chart', 'diagram', 'image'].includes(item.type) && item.image_url &&
      <button className="visual-source" onClick={() => onSource(item)} aria-label={`View ${item.type} evidence on page ${item.page}`}>
        <img loading="lazy" src={item.image_url} alt={`${item.type} source on page ${item.page}`} />
      </button>}
  </div>;
}

function AnswerCard({ entry, onSource }) {
  const result = entry.result;
  return <article className="answer-card">
    <div className="question-label">Your question</div>
    <h3>{entry.question}</h3>
    {entry.pending && <p className="muted" role="status">Finding and checking supporting evidence…</p>}
    {entry.error && <p className="error" role="alert">{entry.error}</p>}
    {result && <>
      <div className={`badge ${result.evidence_status}`}>{result.evidence_status === 'sufficient' ? 'Supported by document' : result.evidence_status === 'ambiguous' ? 'Clarification needed' : 'Insufficient evidence'}</div>
      <p className="answer-text">{result.answer}</p>
      {result.source_pages.length > 0 && <div className="source-list" aria-label="Source pages">
        {result.source_pages.map(page => <button key={page} onClick={() => onSource(result.evidence.find(e => e.page === page))}>Page {page}</button>)}
      </div>}
      {result.calculation && <details className="calculation"><summary>Calculation</summary>
        {result.calculation.steps.map(step => <p key={step.id}>
          <strong>{step.operation.replaceAll('_', ' ')}</strong>: {step.input_values.map((value, i) => `${value} ${step.input_units?.[i] || ''}`.trim()).join(', ')} → {step.result} {step.unit}
        </p>)}
        <small>Results display up to {result.calculation.decimal_places || 6} decimal places.</small>
      </details>}
      {result.evidence.length > 0 && <details className="evidence" open><summary>Supporting evidence ({result.evidence.length})</summary>
        {result.evidence.map((item, i) => <Evidence key={`${item.id}-${i}`} item={item} onSource={onSource} />)}
      </details>}
      {result.warnings?.length > 0 && <details><summary>Answer limitations</summary>{result.warnings.map((text, i) => <p className="notice" key={i}>{text}</p>)}</details>}
      <div className="answer-meta">{(result.latency_ms / 1000).toFixed(1)} s
        {result.estimated_cost_usd != null && ` · Estimated inference cost $${result.estimated_cost_usd.toFixed(6)}`}
      </div>
    </>}
  </article>;
}

export default function App() {
  const [docs, setDocs] = useState([]);
  const [selected, setSelected] = useState('');
  const [page, setPage] = useState(1);
  const [highlight, setHighlight] = useState(null);
  const [question, setQuestion] = useState('');
  const [history, setHistory] = useState({});
  const [asking, setAsking] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [action, setAction] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [dragging, setDragging] = useState(false);
  const [imageError, setImageError] = useState(false);
  const fileInput = useRef(null);
  const preview = useRef(null);
  const doc = docs.find(item => item.doc_id === selected);
  const meta = doc?.pages[page - 1];
  const busy = processing(doc);
  const ready = doc?.status === 'ready' && doc?.index_status === 'ready' && !busy;

  const refresh = useCallback(async () => {
    const list = await request('/api/documents');
    setDocs(list);
    setSelected(prev => list.some(item => item.doc_id === prev) ? prev : list[0]?.doc_id || '');
    return list;
  }, []);

  useEffect(() => {
    let active = true;
    let timer;
    async function poll() {
      try {
        const list = await request('/api/documents');
        if (!active) return;
        setDocs(list);
        setSelected(prev => list.some(item => item.doc_id === prev) ? prev : list[0]?.doc_id || '');
        timer = setTimeout(poll, list.some(processing) ? 2000 : 7000);
      } catch (err) {
        if (active) { setError(err.message); timer = setTimeout(poll, 7000); }
      }
    }
    poll();
    return () => { active = false; clearTimeout(timer); };
  }, []);

  useEffect(() => { setPage(1); setHighlight(null); setQuestion(''); }, [selected]);
  useEffect(() => { setImageError(false); }, [selected, page, busy]);
  useEffect(() => {
    if (!imageError || !busy) return;
    const timer = setTimeout(() => setImageError(false), 2500);
    return () => clearTimeout(timer);
  }, [imageError, busy]);
  useEffect(() => { focusHighlight(); }, [highlight, page]);

  function focusHighlight() {
    const image = preview.current?.querySelector('img');
    if (image?.complete && highlight?.page === page && highlight.bbox && meta) {
      preview.current.scrollTop = Math.max(0, highlight.bbox[1] / meta.height * image.clientHeight - 40);
    }
  }

  async function upload(file) {
    if (!file || uploading) return;
    setError(''); setMessage('');
    if (!file.name.toLowerCase().endsWith('.pdf')) { setError('Choose a PDF file.'); return; }
    setUploading(true);
    try {
      const body = new FormData(); body.append('file', file);
      const result = await request('/api/documents', { method: 'POST', body });
      await refresh();
      setSelected(result.doc_id);
      setMessage(result.duplicate ? 'This PDF is already in your documents.' : 'PDF uploaded. Processing will continue in the background.');
    } catch (err) { setError(err.message); }
    finally { setUploading(false); if (fileInput.current) fileInput.current.value = ''; }
  }

  async function runAction(path, remove = false) {
    if (!doc || action) return;
    setAction(true); setError('');
    const id = doc.doc_id;
    try {
      await request(`/api/documents/${id}${path}`, { method: remove ? 'DELETE' : 'POST' });
      if (remove) setHistory(prev => { const copy = { ...prev }; delete copy[id]; return copy; });
      await refresh();
    } catch (err) { setError(err.message); }
    finally { setAction(false); }
  }

  async function ask(event) {
    event.preventDefault();
    if (!ready || asking || !question.trim()) return;
    const docId = selected, text = question.trim(), id = crypto.randomUUID();
    setAsking(docId); setQuestion('');
    setHistory(prev => ({ ...prev, [docId]: [{ id, question: text, pending: true }, ...(prev[docId] || [])] }));
    try {
      const result = await request(`/api/documents/${docId}/ask`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: text }) });
      setHistory(prev => ({ ...prev, [docId]: prev[docId].map(item => item.id === id ? { ...item, pending: false, result } : item) }));
    } catch (err) {
      setHistory(prev => ({ ...prev, [docId]: (prev[docId] || []).map(item => item.id === id ? { ...item, pending: false, error: err.message } : item) }));
    } finally { setAsking(null); }
  }

  function source(item) {
    if (!item || !doc || item.page < 1 || item.page > doc.page_count) return;
    setPage(item.page); setHighlight(item);
    preview.current?.scrollIntoView({ behavior: 'instant', block: 'nearest' });
  }

  const bbox = highlight?.page === page ? highlight.bbox : null;
  const validBox = meta && Array.isArray(bbox) && bbox.length === 4 && bbox.every(Number.isFinite)
    && bbox[0] >= 0 && bbox[1] >= 0 && bbox[2] <= meta.width && bbox[3] <= meta.height && bbox[2] > bbox[0] && bbox[3] > bbox[1];

  return <div className="app">
    <header className="app-header"><div className="brand-mark" aria-hidden="true">D</div><div><h1>Document Intelligence</h1><p>Ask questions. Follow the evidence.</p></div><span className="header-label">PDF WORKSPACE</span></header>
    {error && <div className="banner error" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError('')}>Dismiss</button></div>}
    {message && <div className="banner" role="status">{message}</div>}
    <main className="workspace">
      <section className="document-panel" aria-label="Document and source preview">
        <div className="panel-heading"><span className="eyebrow">01 / SOURCE DOCUMENT</span><span>{docs.length} document{docs.length === 1 ? '' : 's'}</span></div>
        <label className={`dropzone ${dragging ? 'dragging' : ''} ${uploading ? 'uploading' : ''}`}
          onDragOver={event => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
          onDrop={event => { event.preventDefault(); setDragging(false); upload(event.dataTransfer.files[0]); }}>
          <span className="upload-symbol" aria-hidden="true">↑</span><strong>{uploading ? 'Uploading PDF…' : 'Drop a PDF here or browse files'}</strong><span>Text, scans, tables, charts and diagrams</span>
          <input ref={fileInput} type="file" accept=".pdf,application/pdf" aria-label="Upload PDF" disabled={uploading} onChange={event => upload(event.target.files[0])} />
        </label>
        {docs.length > 0 && <div className="document-select"><label htmlFor="document">Current document</label><div className="select-row">
          <select id="document" value={selected} onChange={event => { setSelected(event.target.value); setMessage(''); }}>{docs.map(item => <option key={item.doc_id} value={item.doc_id}>{item.name}</option>)}</select>
          <button className="quiet danger" disabled={busy || action || asking === selected} onClick={() => runAction('', true)} aria-label="Remove selected document">Remove</button>
        </div></div>}
        {doc ? <>
          <div className="document-status"><span className={`status-dot ${ready ? 'ready' : doc.status === 'failed' ? 'failed' : ''}`} /><strong>{status(doc)}</strong><span>{doc.page_count} pages</span><a href={`/api/documents/${selected}/file`} target="_blank" rel="noreferrer">Open PDF ↗</a></div>
          {[doc.error, doc.visual_error, doc.index_error, ...(doc.warnings || [])].filter(Boolean).map((text, i) => <p className="notice" key={i}>{text}</p>)}
          {!busy && <div className="retry-actions">
            {doc.index_status !== 'ready' && doc.status === 'ready' && <button disabled={action} onClick={() => runAction('/index')}>Prepare search</button>}
            {['failed', 'unavailable'].includes(doc.visual_status) && doc.status === 'ready' && <button disabled={action} onClick={() => runAction('/visuals')}>Retry visual processing</button>}
          </div>}
          <div className="page-toolbar"><button aria-label="Previous page" disabled={page <= 1} onClick={() => { setPage(page - 1); setHighlight(null); }}>←</button>
            <label>Page <input aria-label="Page number" type="number" min="1" max={doc.page_count} value={page} onChange={event => { const value = Number(event.target.value); if (value >= 1 && value <= doc.page_count) { setPage(value); setHighlight(null); } }} /> of {doc.page_count}</label>
            <button aria-label="Next page" disabled={page >= doc.page_count} onClick={() => { setPage(page + 1); setHighlight(null); }}>→</button>
            {highlight && <button className="quiet" onClick={() => setHighlight(null)}>Clear highlight</button>}
          </div>
          <div className="preview" ref={preview}>
            {meta && !imageError ? <div className="page-image"><img key={`${selected}-${page}`} src={meta.image_url} alt={`Page ${page} of ${doc.name}`} onError={() => setImageError(true)} onLoad={focusHighlight} />
              {validBox && <div className="highlight" aria-label="Highlighted evidence region" style={{ left: `${bbox[0] / meta.width * 100}%`, top: `${bbox[1] / meta.height * 100}%`, width: `${(bbox[2] - bbox[0]) / meta.width * 100}%`, height: `${(bbox[3] - bbox[1]) / meta.height * 100}%` }} />}
            </div> : <div className="empty-preview"><strong>{busy ? 'Preparing page preview' : 'Page preview unavailable'}</strong><p>{busy ? 'Pages will appear as processing progresses.' : 'Open the original PDF or retry processing.'}</p></div>}
          </div>
        </> : <div className="empty-preview"><div className="document-icon" aria-hidden="true">▤</div><h2>Your document, in view</h2><p>Upload a PDF to explore its pages and inspect the sources behind each answer.</p></div>}
      </section>
      <section className="answer-panel" aria-label="Questions and answers">
        <div className="panel-heading"><span className="eyebrow">02 / DOCUMENT QUESTIONS</span><span>Evidence first</span></div>
        <form className="question-form" onSubmit={ask}>
          <label htmlFor="question">What would you like to know?</label>
          <textarea id="question" placeholder="Ask about a value, table, chart or process…" maxLength={2000} rows={3} value={question} disabled={!ready || !!asking} onChange={event => setQuestion(event.target.value)} onKeyDown={event => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') { event.preventDefault(); ask(event); } }} />
          <div className="form-footer"><span>{!doc ? 'Upload a document to begin.' : !ready ? 'Questions become available when search is ready.' : 'Answers use this document only.'}</span><button className="primary" type="submit" disabled={!ready || !!asking || !question.trim()}>{asking ? 'Checking evidence…' : 'Ask question ↗'}</button></div>
        </form>
        <div className="history" aria-live="polite">
          {(history[selected] || []).map(entry => <AnswerCard key={entry.id} entry={entry} onSource={source} />)}
          {!(history[selected] || []).length && <div className="answer-empty"><div className="quote-mark" aria-hidden="true">“</div><h2>Answers you can trace</h2><p>Each supported answer links to its source pages, passages, table cells or visual evidence.</p><div className="capabilities"><span>Text & tables</span><span>Charts & diagrams</span><span>Cross-page reasoning</span></div><p className="small">If the evidence is missing or unclear, the engine will say so.</p></div>}
        </div>
      </section>
    </main>
    <footer>Document Intelligence Engine <span>Source pages stay one click away.</span></footer>
  </div>;
}
