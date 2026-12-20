import { useEffect, useState } from 'react';
import { request } from '../services/api.js';

export default function useQuestions(selected, ready) {
  const [question, setQuestion] = useState('');
  const [history, setHistory] = useState({});
  const [asking, setAsking] = useState(null);

  useEffect(() => {
    setQuestion('');
  }, [selected]);

  function updateAnswer(docId, id, patch) {
    setHistory((previous) => ({
      ...previous,
      [docId]: (previous[docId] || []).map((item) =>
        item.id === id ? { ...item, pending: false, ...patch } : item
      ),
    }));
  }

  async function ask(event) {
    event.preventDefault();
    if (!ready || asking || !question.trim()) return;
    const docId = selected;
    const text = question.trim();
    const id = crypto.randomUUID();
    setAsking(docId);
    setQuestion('');
    setHistory((previous) => ({
      ...previous,
      [docId]: [
        { id, question: text, pending: true },
        ...(previous[docId] || []),
      ],
    }));
    try {
      const result = await request(`/api/documents/${docId}/ask`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: text }),
      });
      updateAnswer(docId, id, { result });
    } catch (err) {
      updateAnswer(docId, id, { error: err.message });
    } finally {
      setAsking(null);
    }
  }

  function clearHistory(docId) {
    setHistory((previous) => {
      const copy = { ...previous };
      delete copy[docId];
      return copy;
    });
  }

  return {
    question,
    setQuestion,
    asking,
    ask,
    entries: history[selected] || [],
    clearHistory,
  };
}
