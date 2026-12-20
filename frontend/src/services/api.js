const apiOrigin = (import.meta.env.VITE_API_URL || '')
  .trim()
  .replace(/\/+$/, '');

export const demoAuth = import.meta.env.VITE_DEMO_AUTH === 'true';
let accessToken = '';
try {
  accessToken = sessionStorage.getItem('klarixa-demo-access') || '';
} catch {
  /* Session storage may be disabled by the browser. */
}

export function getAccessToken() {
  return accessToken;
}

export function setAccessToken(value) {
  accessToken = value;
  try {
    if (value) sessionStorage.setItem('klarixa-demo-access', value);
    else sessionStorage.removeItem('klarixa-demo-access');
  } catch {
    /* The current tab can still use its in-memory token. */
  }
}

export function signOut() {
  setAccessToken('');
  window.dispatchEvent(new Event('demo:unauthorized'));
}

export function apiUrl(path) {
  return `${apiOrigin}${path}`;
}

async function fetchResponse(path, options = {}) {
  let response;
  try {
    const headers = new Headers(options.headers);
    if (demoAuth && accessToken)
      headers.set('Authorization', `Bearer ${accessToken}`);
    response = await fetch(apiUrl(path), { ...options, headers });
  } catch {
    throw new Error(
      'Cannot reach the server. Check your connection and try again.'
    );
  }
  if (!response.ok) {
    if (demoAuth && response.status === 401) signOut();
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `Request failed (${response.status}). Please try again.`
    );
  }
  return response;
}

export async function request(path, options = {}) {
  const response = await fetchResponse(path, options);
  return response.status === 204 ? null : response.json();
}

export async function requestBlob(path) {
  return (await fetchResponse(path)).blob();
}
