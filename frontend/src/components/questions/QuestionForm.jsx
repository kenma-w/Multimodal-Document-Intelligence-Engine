export default function QuestionForm({
  doc,
  ready,
  asking,
  question,
  onQuestionChange,
  onAsk,
}) {
  function keyDown(event) {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      event.preventDefault();
      onAsk(event);
    }
  }

  return (
    <form className="question-form" onSubmit={onAsk}>
      <label htmlFor="question">What would you like to know?</label>
      <textarea
        id="question"
        placeholder="Ask about a value, table, chart or process…"
        maxLength={2000}
        rows={3}
        value={question}
        disabled={!ready || !!asking}
        onKeyDown={keyDown}
        onChange={(event) => onQuestionChange(event.target.value)}
      />
      <div className="form-footer">
        <span>
          {!doc
            ? 'Upload a document to begin.'
            : !ready
              ? 'Questions become available when search is ready.'
              : 'Answers use this document only.'}
        </span>
        <button
          className="primary"
          type="submit"
          disabled={!ready || !!asking || !question.trim()}
        >
          {asking ? 'Checking evidence…' : 'Ask question ↗'}
        </button>
      </div>
    </form>
  );
}
