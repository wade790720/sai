// Calls to the local Sai runtime (pure: fetch is injectable, no chrome.*). Never logs the token.
import { t } from './i18n.js';
export const INTENTS = ['INSIGHT', 'DISAGREE', 'QUESTION', 'APPLY'];

const message = (code) => t(`api_${code}`); // repair | offline | timeout | unverified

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
    return { ok: false, code, message: message(code) };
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
    return { ok: false, code: 'repair', status: res.status, message: message('repair') };
  }
  const detail = data?.error?.message || data?.error || data?.detail?.message || data?.detail?.code || data?.detail;
  return { ok: false, code: 'refused', status: res.status, message: t('api_refused', typeof detail === 'string' ? detail : 'HTTP ' + res.status) };
}

// null when a highlight payload is acceptable, else a sentence for the person.
export function highlightProblem({ quote, note, intent, anchor } = {}) {
  if (typeof quote !== 'string' || !quote.trim() || quote.length > 500) return t('hl_quote');
  if (note != null && (typeof note !== 'string' || note.length > 2000)) return t('hl_note');
  if (!INTENTS.includes(intent)) return t('hl_intent');
  if (anchor?.kind === 'video') {
    if (!/^youtube:[A-Za-z0-9_-]{11}$/.test(anchor.source_ref || '') || !(anchor.t_start >= 0)) return t('hl_videoPos');
  } else if (anchor?.kind === 'web') {
    if (!/^https?:\/\//.test(anchor.url || '') || !anchor.exact) return t('hl_pageAddr');
  } else return t('hl_noPlace');
  return null;
}

const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('');

// HMAC-SHA256(key = sha256(token) bytes, challenge): what the paired runtime answers on /v1/capture/hello.
export async function helloProof(token, challenge, subtle = globalThis.crypto.subtle) {
  const enc = new TextEncoder();
  const keyBytes = await subtle.digest('SHA-256', enc.encode(token));
  const key = await subtle.importKey('raw', keyBytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return hex(await subtle.sign('HMAC', key, enc.encode(challenge)));
}

// Asks the runtime to prove it holds this pairing, sending no token. Never returns code 'repair':
// a squatter on the port must not make the extension drop a good token.
export async function verifyRuntime({ runtime, token, fetchImpl, timeoutMs, randomBytes = (n) => globalThis.crypto.getRandomValues(new Uint8Array(n)) }) {
  const challenge = hex(randomBytes(32));
  const res = await callRuntime({ runtime, path: `/v1/capture/hello?challenge=${challenge}`, fetchImpl, timeoutMs });
  if (res.code === 'offline' || res.code === 'timeout') return res;
  if (res.ok && typeof res.data?.proof === 'string' && res.data.proof === await helloProof(token, challenge)) return { ok: true };
  return { ok: false, code: 'unverified', message: message('unverified') };
}

// A token-bearing call, sent only after this runtime proved it holds the pairing. `verified` caches the
// proof per runtime + token for the caller's life (a service worker or a popup page); any failure clears it.
export async function callVerified({ verified, runtime, token, ...rest }) {
  const key = `${runtime}
${token}`;
  if (!verified.has(key)) {
    const v = await verifyRuntime({ runtime, token, fetchImpl: rest.fetchImpl, timeoutMs: rest.timeoutMs });
    if (!v.ok) return v;
    verified.add(key);
  }
  const res = await callRuntime({ runtime, token, ...rest });
  if (res.ok) return res;
  verified.delete(key);
  // 'repair' stands only when the runtime still proves the pairing; then the token truly is refused.
  if (res.code === 'repair') {
    const v = await verifyRuntime({ runtime, token, fetchImpl: rest.fetchImpl, timeoutMs: rest.timeoutMs });
    if (!v.ok) return v;
  }
  return res;
}
