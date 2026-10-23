// Calls to the local Sai runtime (pure: fetch is injectable, no chrome.*). Never logs the token.
export const INTENTS = ['INSIGHT', 'DISAGREE', 'QUESTION', 'APPLY'];

const MESSAGES = {
  repair: 'Sai no longer accepts this connection. Connect again: Sai Settings, then the extension popup.',
  offline: "Sai isn't running. Start Sai on this computer and try again.",
  timeout: 'Sai did not answer in time. Try again.',
};

export async function callRuntime({ runtime, path, method = 'GET', token, body, timeoutMs = 8000, fetchImpl = globalThis.fetch }) {
  const headers = {};
  if (token) headers['X-Sai-Capture-Token'] = token;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  let res;
  try {
    res = await fetchImpl(runtime + path, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      signal: ctrl.signal, credentials: 'omit', cache: 'no-store',
    });
  } catch (e) {
    const code = e?.name === 'AbortError' ? 'timeout' : 'offline';
    return { ok: false, code, message: MESSAGES[code] };
  } finally {
    clearTimeout(timer);
  }
  let data = null;
  try { data = await res.json(); } catch { /* empty or non-JSON body */ }
  if (res.ok) return { ok: true, status: res.status, data };
  // Only Sai's own token refusals mean "pair again"; another 401/403 (a different service on the port,
  // a Host or origin refusal) must not delete a good token.
  const errCode = typeof data?.error === 'string' ? data.error : '';
  if ((res.status === 401 || res.status === 403) && ['capture_unauthorized', 'forbidden_origin', 'origin_mismatch', 'invalid_code'].includes(errCode)) {
    return { ok: false, code: 'repair', status: res.status, message: MESSAGES.repair };
  }
  const detail = data?.error?.message || data?.error || data?.detail?.message || data?.detail?.code || data?.detail;
  return { ok: false, code: 'refused', status: res.status, message: `Sai refused this (${typeof detail === 'string' ? detail : 'HTTP ' + res.status}).` };
}

// null when a highlight payload is acceptable, else a sentence for the person.
export function highlightProblem({ quote, note, intent, anchor } = {}) {
  if (typeof quote !== 'string' || !quote.trim() || quote.length > 500) return 'The quote must be 1 to 500 characters.';
  if (note != null && (typeof note !== 'string' || note.length > 2000)) return 'The note must be 2000 characters or fewer.';
  if (!INTENTS.includes(intent)) return 'Choose an intent.';
  if (anchor?.kind === 'video') {
    if (!/^youtube:[A-Za-z0-9_-]{11}$/.test(anchor.source_ref || '') || !(anchor.t_start >= 0)) return 'The video position is missing.';
  } else if (anchor?.kind === 'web') {
    if (!/^https?:\/\//.test(anchor.url || '') || !anchor.exact) return 'The page address is missing.';
  } else return 'The highlight has no place to return to.';
  return null;
}
