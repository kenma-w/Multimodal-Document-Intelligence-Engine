import { useState } from 'react';
import { request, setAccessToken } from '../services/api.js';

export default function DemoAccessPage({ onAuthenticated }) {
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event) {
    event.preventDefault();
    if (busy || !code.trim()) return;
    setBusy(true);
    setError('');
    setAccessToken(code.trim());
    try {
      await request('/api/documents');
      onAuthenticated();
    } catch (err) {
      setAccessToken('');
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="demo-access">
      <section className="answer-panel">
        <div className="panel-heading">
          <span className="eyebrow">DOCUMENT INTELLIGENCE DEMO</span>
        </div>
        <form className="question-form" onSubmit={submit}>
          <h1>Open the demo workspace</h1>
          <p>Enter the access code shared by the demo owner.</p>
          <label htmlFor="demo-code">Demo access code</label>
          <input
            id="demo-code"
            type="password"
            autoComplete="current-password"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            required
          />
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="primary" disabled={busy || !code.trim()}>
            {busy ? 'Checking access…' : 'Open demo'}
          </button>
        </form>
      </section>
    </main>
  );
}
