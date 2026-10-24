// Runtime address rules (pure, no chrome.*). Default: a loopback Sai over http. A hosted Sai is https only.
export const DEFAULT_RUNTIME = 'http://127.0.0.1:8787';
const LOOPBACK = new Set(['127.0.0.1', 'localhost']);

export function parseRuntimeAddress(input) {
  let u;
  try { u = new URL(String(input ?? '').trim()); } catch { return { ok: false, reason: 'Enter an address like http://127.0.0.1:8787.' }; }
  if (u.username || u.password || u.search || u.hash || u.pathname !== '/') return { ok: false, reason: 'Enter only the address and port, with no path.' };
  if (u.protocol === 'https:') return { ok: true, origin: u.origin };
  if (u.protocol !== 'http:') return { ok: false, reason: 'Use http:// for a Sai on this computer, or https:// for a hosted Sai.' };
  if (!LOOPBACK.has(u.hostname)) return { ok: false, reason: 'Plain http:// is allowed only for 127.0.0.1 or localhost; use https:// elsewhere.' };
  if (!u.port) return { ok: false, reason: 'Include the port, for example :8787.' };
  return { ok: true, origin: u.origin };
}
