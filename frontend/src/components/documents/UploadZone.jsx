import { useRef, useState } from 'react';

export default function UploadZone({ uploading, onUpload }) {
  const [dragging, setDragging] = useState(false);
  const input = useRef(null);

  async function upload(file) {
    await onUpload(file);
    if (input.current) input.current.value = '';
  }

  function drop(event) {
    event.preventDefault();
    setDragging(false);
    upload(event.dataTransfer.files[0]);
  }

  return (
    <label
      className={`dropzone ${dragging ? 'dragging' : ''} ${uploading ? 'uploading' : ''}`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={drop}
    >
      <span className="upload-symbol" aria-hidden="true">
        ↑
      </span>
      <strong>
        {uploading ? 'Uploading PDF…' : 'Drop a PDF here or browse files'}
      </strong>
      <span>Text, scans, tables, charts and diagrams</span>
      <input
        ref={input}
        type="file"
        accept=".pdf,application/pdf"
        aria-label="Upload PDF"
        disabled={uploading}
        onChange={(event) => upload(event.target.files[0])}
      />
    </label>
  );
}
