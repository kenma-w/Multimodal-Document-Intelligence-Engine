import { useEffect, useRef, useState } from 'react';
import { apiUrl } from '../../services/api.js';

export default function DocumentPreview({
  doc,
  busy,
  page,
  onPageChange,
  highlight,
  onClearHighlight,
}) {
  const preview = useRef(null);
  const [imageError, setImageError] = useState(false);
  const meta = doc.pages[page - 1];
  const bbox = highlight?.page === page ? highlight.bbox : null;
  const validBox =
    meta &&
    Array.isArray(bbox) &&
    bbox.length === 4 &&
    bbox.every(Number.isFinite) &&
    bbox[0] >= 0 &&
    bbox[1] >= 0 &&
    bbox[2] <= meta.width &&
    bbox[3] <= meta.height &&
    bbox[2] > bbox[0] &&
    bbox[3] > bbox[1];

  useEffect(() => {
    setImageError(false);
  }, [doc.doc_id, page, busy]);
  useEffect(() => {
    if (!imageError || !busy) return;
    const timer = setTimeout(() => setImageError(false), 2500);
    return () => clearTimeout(timer);
  }, [imageError, busy]);
  useEffect(() => {
    if (highlight)
      preview.current?.scrollIntoView({
        behavior: 'instant',
        block: 'nearest',
      });
    focusHighlight();
  }, [highlight, page]);

  function focusHighlight() {
    const image = preview.current?.querySelector('img');
    if (image?.complete && highlight?.page === page && highlight.bbox && meta) {
      preview.current.scrollTop = Math.max(
        0,
        (highlight.bbox[1] / meta.height) * image.clientHeight - 40
      );
    }
  }

  const highlightStyle = validBox
    ? {
        left: `${(bbox[0] / meta.width) * 100}%`,
        top: `${(bbox[1] / meta.height) * 100}%`,
        width: `${((bbox[2] - bbox[0]) / meta.width) * 100}%`,
        height: `${((bbox[3] - bbox[1]) / meta.height) * 100}%`,
      }
    : null;

  return (
    <>
      <div className="page-toolbar">
        <button
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        >
          ←
        </button>
        <label>
          Page{' '}
          <input
            aria-label="Page number"
            type="number"
            min="1"
            max={doc.page_count}
            value={page}
            onChange={(event) => onPageChange(Number(event.target.value))}
          />{' '}
          of {doc.page_count}
        </label>
        <button
          aria-label="Next page"
          disabled={page >= doc.page_count}
          onClick={() => onPageChange(page + 1)}
        >
          →
        </button>
        {highlight && (
          <button className="quiet" onClick={onClearHighlight}>
            Clear highlight
          </button>
        )}
      </div>
      <div className="preview" ref={preview}>
        {meta && !imageError ? (
          <div className="page-image">
            <img
              key={`${doc.doc_id}-${page}`}
              src={apiUrl(meta.image_url)}
              alt={`Page ${page} of ${doc.name}`}
              onError={() => setImageError(true)}
              onLoad={focusHighlight}
            />
            {highlightStyle && (
              <div
                className="highlight"
                aria-label="Highlighted evidence region"
                style={highlightStyle}
              />
            )}
          </div>
        ) : (
          <div className="empty-preview">
            <strong>
              {busy ? 'Preparing page preview' : 'Page preview unavailable'}
            </strong>
            <p>
              {busy
                ? 'Pages will appear as processing progresses.'
                : 'Open the original PDF or retry processing.'}
            </p>
          </div>
        )}
      </div>
    </>
  );
}
