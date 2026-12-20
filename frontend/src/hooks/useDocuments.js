import { useCallback, useEffect, useState } from 'react';
import { request } from '../services/api.js';
import { processing } from '../utils/documents.js';

export default function useDocuments() {
  const [docs, setDocs] = useState([]);
  const [selected, setSelected] = useState('');
  const [uploading, setUploading] = useState(false);
  const [action, setAction] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const doc = docs.find((item) => item.doc_id === selected);
  const busy = processing(doc);
  const ready =
    doc?.status === 'ready' && doc?.index_status === 'ready' && !busy;

  const update = useCallback((list) => {
    setDocs(list);
    setSelected((previous) =>
      list.some((item) => item.doc_id === previous)
        ? previous
        : list[0]?.doc_id || ''
    );
  }, []);

  useEffect(() => {
    let active = true;
    let timer;
    async function poll() {
      try {
        const list = await request('/api/documents');
        if (!active) return;
        update(list);
        timer = setTimeout(poll, list.some(processing) ? 2000 : 7000);
      } catch (err) {
        if (active) {
          setError(err.message);
          timer = setTimeout(poll, 7000);
        }
      }
    }
    poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [update]);

  async function refresh() {
    update(await request('/api/documents'));
  }

  async function upload(file) {
    if (!file || uploading) return;
    setError('');
    setMessage('');
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setError('Choose a PDF file.');
      return;
    }
    setUploading(true);
    try {
      const body = new FormData();
      body.append('file', file);
      const result = await request('/api/documents', { method: 'POST', body });
      await refresh();
      setSelected(result.doc_id);
      setMessage(
        result.duplicate
          ? 'This PDF is already in your documents.'
          : 'PDF uploaded. Processing will continue in the background.'
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setUploading(false);
    }
  }

  async function runAction(path, remove = false) {
    if (!doc || action) return;
    setAction(true);
    setError('');
    const id = doc.doc_id;
    try {
      await request(`/api/documents/${id}${path}`, {
        method: remove ? 'DELETE' : 'POST',
      });
      await refresh();
      return id;
    } catch (err) {
      setError(err.message);
    } finally {
      setAction(false);
    }
  }

  function selectDocument(id) {
    setSelected(id);
    setMessage('');
  }

  return {
    docs,
    selected,
    doc,
    busy,
    ready,
    uploading,
    action,
    error,
    message,
    upload,
    runAction,
    selectDocument,
    dismissError: () => setError(''),
  };
}
