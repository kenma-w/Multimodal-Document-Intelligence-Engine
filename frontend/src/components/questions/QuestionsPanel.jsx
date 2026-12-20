import AnswerCard from './AnswerCard.jsx';
import QuestionForm from './QuestionForm.jsx';

export default function QuestionsPanel({
  doc,
  ready,
  asking,
  question,
  onQuestionChange,
  onAsk,
  entries,
  onSource,
}) {
  return (
    <section className="answer-panel" aria-label="Questions and answers">
      <div className="panel-heading">
        <span className="eyebrow">02 / DOCUMENT QUESTIONS</span>
        <span>Evidence first</span>
      </div>
      <QuestionForm
        doc={doc}
        ready={ready}
        asking={asking}
        question={question}
        onQuestionChange={onQuestionChange}
        onAsk={onAsk}
      />
      <div className="history" aria-live="polite">
        {entries.map((entry) => (
          <AnswerCard key={entry.id} entry={entry} onSource={onSource} />
        ))}
        {!entries.length && (
          <div className="answer-empty">
            <div className="quote-mark" aria-hidden="true">
              “
            </div>
            <h2>Answers you can trace</h2>
            <p>
              Each supported answer links to its source pages, passages, table
              cells or visual evidence.
            </p>
            <div className="capabilities">
              <span>Text & tables</span>
              <span>Charts & diagrams</span>
              <span>Cross-page reasoning</span>
            </div>
            <p className="small">
              If the evidence is missing or unclear, the engine will say so.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
