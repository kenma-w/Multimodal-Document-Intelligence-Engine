import { useEffect, useState } from 'react';
import WorkspaceLayout from '../components/layout/WorkspaceLayout.jsx';
import DocumentPanel from '../components/documents/DocumentPanel.jsx';
import DocumentPreview from '../components/documents/DocumentPreview.jsx';
import QuestionsPanel from '../components/questions/QuestionsPanel.jsx';
import useDocuments from '../hooks/useDocuments.js';
import useQuestions from '../hooks/useQuestions.js';

export default function WorkspacePage() {
  const documents = useDocuments();
  const { docs, selected, doc, busy, ready, uploading, action } = documents;
  const questions = useQuestions(selected, ready);
  const [page, setPage] = useState(1);
  const [highlight, setHighlight] = useState(null);

  useEffect(() => {
    setPage(1);
    setHighlight(null);
  }, [selected]);

  function changePage(value) {
    if (doc && value >= 1 && value <= doc.page_count) {
      setPage(value);
      setHighlight(null);
    }
  }

  function showSource(item) {
    if (!item || !doc || item.page < 1 || item.page > doc.page_count) return;
    setPage(item.page);
    setHighlight(item);
  }

  async function runAction(path, remove) {
    const id = await documents.runAction(path, remove);
    if (remove && id) questions.clearHistory(id);
  }

  return (
    <WorkspaceLayout
      error={documents.error}
      message={documents.message}
      onDismiss={documents.dismissError}
    >
      <DocumentPanel
        docs={docs}
        selected={selected}
        doc={doc}
        busy={busy}
        ready={ready}
        uploading={uploading}
        action={action}
        asking={questions.asking}
        onSelect={documents.selectDocument}
        onUpload={documents.upload}
        onAction={runAction}
      >
        {doc && (
          <DocumentPreview
            key={doc.doc_id}
            doc={doc}
            busy={busy}
            page={page}
            onPageChange={changePage}
            highlight={highlight}
            onClearHighlight={() => setHighlight(null)}
          />
        )}
      </DocumentPanel>
      <QuestionsPanel
        doc={doc}
        ready={ready}
        asking={questions.asking}
        question={questions.question}
        onQuestionChange={questions.setQuestion}
        onAsk={questions.ask}
        entries={questions.entries}
        onSource={showSource}
      />
    </WorkspaceLayout>
  );
}
