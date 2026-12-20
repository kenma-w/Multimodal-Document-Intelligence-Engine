export async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error('Cannot reach the server. Check your connection and try again.');
  }
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${response.status}). Please try again.`);
  }
  return body;
}

export function status(doc) {
  if (!doc) return 'No document';
  if (doc.status === 'failed') return 'Processing failed';
  if (doc.status === 'processing') return 'Reading document';
  if (['pending', 'processing'].includes(doc.visual_status)) return 'Understanding visuals';
  if (['pending', 'processing'].includes(doc.index_status)) return 'Preparing search';
  if (doc.index_status !== 'ready') return 'Search unavailable';
  return ['failed', 'unavailable'].includes(doc.visual_status) ? 'Ready with limitations' : 'Ready';
}

export function processing(doc) {
  return doc?.status === 'processing' || ['pending', 'processing'].includes(doc?.visual_status)
    || ['pending', 'processing'].includes(doc?.index_status);
}
