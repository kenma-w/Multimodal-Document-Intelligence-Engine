import { apiUrl } from '../../services/api.js';
import { status } from '../../utils/documents.js';
import UploadZone from './UploadZone.jsx';

export default function DocumentPanel({
  docs,
  selected,
  doc,
  busy,
  ready,
  uploading,
  action,
  asking,
  onSelect,
  onUpload,
  onAction,
  children,
}) {
  return (
    <section
      className="document-panel"
      aria-label="Document and source preview"
    >
      <div className="panel-heading">
        <span className="eyebrow">01 / SOURCE DOCUMENT</span>
        <span>
          {docs.length} document{docs.length === 1 ? '' : 's'}
        </span>
      </div>
      <UploadZone uploading={uploading} onUpload={onUpload} />
      {docs.length > 0 && (
        <div className="document-select">
          <label htmlFor="document">Current document</label>
          <div className="select-row">
            <select
              id="document"
              value={selected}
              onChange={(event) => onSelect(event.target.value)}
            >
              {docs.map((item) => (
                <option key={item.doc_id} value={item.doc_id}>
                  {item.name}
                </option>
              ))}
            </select>
            <button
              className="quiet danger"
              disabled={busy || action || asking === selected}
              onClick={() => onAction('', true)}
              aria-label="Remove selected document"
            >
              Remove
            </button>
          </div>
        </div>
      )}
      {doc ? (
        <>
          <div className="document-status">
            <span
              className={`status-dot ${ready ? 'ready' : doc.status === 'failed' ? 'failed' : ''}`}
            />
            <strong>{status(doc)}</strong>
            <span>{doc.page_count} pages</span>
            <a
              href={apiUrl(`/api/documents/${selected}/file`)}
              target="_blank"
              rel="noreferrer"
            >
              Open PDF ↗
            </a>
          </div>
          {[
            doc.error,
            doc.visual_error,
            doc.index_error,
            ...(doc.warnings || []),
          ]
            .filter(Boolean)
            .map((text, index) => (
              <p className="notice" key={index}>
                {text}
              </p>
            ))}
          {!busy && (
            <div className="retry-actions">
              {doc.index_status !== 'ready' && doc.status === 'ready' && (
                <button disabled={action} onClick={() => onAction('/index')}>
                  Prepare search
                </button>
              )}
              {['failed', 'unavailable'].includes(doc.visual_status) &&
                doc.status === 'ready' && (
                  <button
                    disabled={action}
                    onClick={() => onAction('/visuals')}
                  >
                    Retry visual processing
                  </button>
                )}
            </div>
          )}
          {children}
        </>
      ) : (
        <div className="empty-preview">
          <div className="document-icon" aria-hidden="true">
            ▤
          </div>
          <h2>Your document, in view</h2>
          <p>
            Upload a PDF to explore its pages and inspect the sources behind
            each answer.
          </p>
        </div>
      )}
    </section>
  );
}
