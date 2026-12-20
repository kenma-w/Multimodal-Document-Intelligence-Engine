const apiOrigin = (import.meta.env.VITE_API_URL || '')
  .trim()
  .replace(/\/+$/, '');

export function apiUrl(path) {
  return `${apiOrigin}${path}`;
}

export async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(apiUrl(path), options);
  } catch {
    throw new Error(
      'Cannot reach the server. Check your connection and try again.'
    );
  }
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `Request failed (${response.status}). Please try again.`
    );
  }
  return body;
}
