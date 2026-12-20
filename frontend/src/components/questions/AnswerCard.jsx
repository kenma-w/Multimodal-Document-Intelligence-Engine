import Evidence from './Evidence.jsx';

export default function AnswerCard({ entry, onSource }) {
  const result = entry.result;
  return (
    <article className="answer-card">
      <div className="question-label">Your question</div>
      <h3>{entry.question}</h3>
      {entry.pending && (
        <p className="muted" role="status">
          Finding and checking supporting evidence…
        </p>
      )}
      {entry.error && (
        <p className="error" role="alert">
          {entry.error}
        </p>
      )}
      {result && (
        <>
          <div className={`badge ${result.evidence_status}`}>
            {result.evidence_status === 'sufficient'
              ? 'Supported by document'
              : result.evidence_status === 'ambiguous'
                ? 'Clarification needed'
                : 'Insufficient evidence'}
          </div>
          <p className="answer-text">{result.answer}</p>
          {result.source_pages.length > 0 && (
            <div className="source-list" aria-label="Source pages">
              {result.source_pages.map((page) => (
                <button
                  key={page}
                  onClick={() =>
                    onSource(result.evidence.find((e) => e.page === page))
                  }
                >
                  Page {page}
                </button>
              ))}
            </div>
          )}
          {result.calculation && (
            <details className="calculation">
              <summary>Calculation</summary>
              {result.calculation.steps.map((step) => (
                <p key={step.id}>
                  <strong>{step.operation.replaceAll('_', ' ')}</strong>:{' '}
                  {step.input_values
                    .map((value, i) =>
                      `${value} ${step.input_units?.[i] || ''}`.trim()
                    )
                    .join(', ')}{' '}
                  → {step.result} {step.unit}
                </p>
              ))}
              <small>
                Results display up to {result.calculation.decimal_places || 6}{' '}
                decimal places.
              </small>
            </details>
          )}
          {result.evidence.length > 0 && (
            <details className="evidence" open>
              <summary>Supporting evidence ({result.evidence.length})</summary>
              {result.evidence.map((item, i) => (
                <Evidence
                  key={`${item.id}-${i}`}
                  item={item}
                  onSource={onSource}
                />
              ))}
            </details>
          )}
          {result.warnings?.length > 0 && (
            <details>
              <summary>Answer limitations</summary>
              {result.warnings.map((text, i) => (
                <p className="notice" key={i}>
                  {text}
                </p>
              ))}
            </details>
          )}
          <div className="answer-meta">
            {(result.latency_ms / 1000).toFixed(1)} s
            {result.estimated_cost_usd != null &&
              ` · Estimated inference cost $${result.estimated_cost_usd.toFixed(6)}`}
          </div>
        </>
      )}
    </article>
  );
}
