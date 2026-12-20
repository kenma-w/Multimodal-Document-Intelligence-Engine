export function status(doc) {
  if (!doc) return 'No document';
  if (doc.status === 'failed') return 'Processing failed';
  if (doc.status === 'processing') return 'Reading document';
  if (['pending', 'processing'].includes(doc.visual_status))
    return 'Understanding visuals';
  if (['pending', 'processing'].includes(doc.index_status))
    return 'Preparing search';
  if (doc.index_status !== 'ready') return 'Search unavailable';
  return ['failed', 'unavailable'].includes(doc.visual_status)
    ? 'Ready with limitations'
    : 'Ready';
}

export function processing(doc) {
  return (
    doc?.status === 'processing' ||
    ['pending', 'processing'].includes(doc?.visual_status) ||
    ['pending', 'processing'].includes(doc?.index_status)
  );
}
