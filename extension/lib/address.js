// Runtime address rules (pure, no chrome.*). The extension talks only to a loopback Sai.
export const DEFAULT_RUNTIME = 'http://127.0.0.1:8787';

export function parseRuntimeAddress(input) {
  let u;
  try { u = new URL(String(input ?? '').trim()); } catch { return { ok: false, reason: 'Enter an address like http://127.0.0.1:8787.' }; }
  if (u.protocol !== 'http:') return { ok: false, reason: 'Use http:// — Sai runs on this computer.' };
  if (u.hostname !== '127.0.0.1' && u.hostname !== 'localhost') return { ok: false, reason: 'Only 127.0.0.1 or localhost is allowed.' };
  if (!u.port) return { ok: false, reason: 'Include the port, for example :8787.' };
  if (u.username || u.password || u.search || u.hash || u.pathname !== '/') return { ok: false, reason: 'Enter only the address and port, with no path.' };
  return { ok: true, origin: u.origin };
}
