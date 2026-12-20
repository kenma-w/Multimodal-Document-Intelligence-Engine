import { useState } from 'react';
import { apiUrl, demoAuth, requestBlob } from '../../services/api.js';

export default function PdfLink({ docId }) {
  const [error, setError] = useState('');
  const path = `/api/documents/${docId}/file`;

  async function open(event) {
    if (!demoAuth) return;
    event.preventDefault();
    const tab = window.open('about:blank', '_blank');
    if (tab) tab.opener = null;
    setError('');
    try {
      if (!tab) throw new Error('Allow popups to open the original PDF.');
      const blob = await requestBlob(path);
      const url = URL.createObjectURL(blob);
      tab.location.href = url;
      setTimeout(() => URL.revokeObjectURL(url), 300000);
    } catch (err) {
      tab?.close();
      setError(err.message);
    }
  }

  return (
    <>
      <a
        href={demoAuth ? '#' : apiUrl(path)}
        target="_blank"
        rel="noreferrer"
        onClick={open}
      >
        Open PDF ↗
      </a>
      {error && (
        <span className="error" role="alert">
          {error}
        </span>
      )}
    </>
  );
}
