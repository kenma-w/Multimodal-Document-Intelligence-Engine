import { demoAuth, signOut } from '../../services/api.js';

export default function WorkspaceLayout({
  error,
  message,
  onDismiss,
  children,
}) {
  return (
    <div className="app">
      <header className="app-header">
        <div className="brand-mark" aria-hidden="true">
          D
        </div>
        <div>
          <h1>Document Intelligence</h1>
          <p>Ask questions. Follow the evidence.</p>
        </div>
        <span className="header-label">PDF WORKSPACE</span>
        {demoAuth && (
          <button className="quiet" onClick={signOut}>
            Sign out
          </button>
        )}
      </header>
      {error && (
        <div className="banner error" role="alert">
          {error}
          <button aria-label="Dismiss error" onClick={onDismiss}>
            Dismiss
          </button>
        </div>
      )}
      {message && (
        <div className="banner" role="status">
          {message}
        </div>
      )}
      <main className="workspace">{children}</main>
      <footer>
        Document Intelligence Engine{' '}
        <span>Source pages stay one click away.</span>
      </footer>
    </div>
  );
}
