// Runtime address rules (pure, no chrome.*). Default: a loopback Sai over http. A hosted Sai is https only.
import { t } from './i18n.js';
export const DEFAULT_RUNTIME = 'http://127.0.0.1:8787';
const LOOPBACK = new Set(['127.0.0.1', 'localhost']);

export function parseRuntimeAddress(input) {
  let u;
  try { u = new URL(String(input ?? '').trim()); } catch { return { ok: false, reason: t('addr_bad') }; }
  if (u.username || u.password || u.search || u.hash || u.pathname !== '/') return { ok: false, reason: t('addr_noPath') };
  if (u.protocol === 'https:') return { ok: true, origin: u.origin };
  if (u.protocol !== 'http:') return { ok: false, reason: t('addr_scheme') };
  if (!LOOPBACK.has(u.hostname)) return { ok: false, reason: t('addr_loopbackOnly') };
  if (!u.port) return { ok: false, reason: t('addr_port') };
  return { ok: true, origin: u.origin };
}
