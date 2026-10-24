// YouTube caption helpers (pure, no chrome.*, no DOM).
export const MAX_LINES = 4000;
export const MAX_BYTES = 400 * 1024;
export const MAX_LINE_CHARS = 500;
export const MAX_META_CHARS = 200;

export function videoIdFromUrl(href) {
  try {
    const u = new URL(href);
    if (u.hostname !== 'www.youtube.com' || u.pathname !== '/watch') return null;
    const v = u.searchParams.get('v');
    return v && /^[A-Za-z0-9_-]{11}$/.test(v) ? v : null;
  } catch { return null; }
}

// Reads `ytInitialPlayerResponse = {...};` out of a watch page's HTML.
export function extractPlayerResponse(html) {
  const at = html.indexOf('ytInitialPlayerResponse');
  if (at < 0) return null;
  const start = html.indexOf('{', at);
  if (start < 0) return null;
  let depth = 0, inStr = false, esc = false;
  for (let i = start; i < html.length; i++) {
    const c = html[i];
    if (inStr) {
      if (esc) esc = false;
      else if (c === '\\') esc = true;
      else if (c === '"') inStr = false;
    } else if (c === '"') inStr = true;
    else if (c === '{') depth++;
    else if (c === '}' && --depth === 0) {
      try { return JSON.parse(html.slice(start, i + 1)); } catch { return null; }
    }
  }
  return null;
}

// Prefer a human track in the person's language, then any human track, then auto (asr).
export function pickCaptionTrack(tracks, lang = 'en') {
  if (!Array.isArray(tracks) || !tracks.length) return null;
  const base = String(lang).toLowerCase().split('-')[0];
  const inLang = (t) => String(t.languageCode || '').toLowerCase().split('-')[0] === base;
  const human = tracks.filter((t) => t.kind !== 'asr');
  return human.find(inLang) || human[0] || tracks.find(inLang) || tracks[0];
}

// The json3 URL for a track; null unless it stays on www.youtube.com.
export function json3Url(baseUrl) {
  try {
    const u = new URL(baseUrl, 'https://www.youtube.com');
    if (u.origin !== 'https://www.youtube.com') return null;
    u.searchParams.set('fmt', 'json3');
    return u.href;
  } catch { return null; }
}

// json3: {events:[{tStartMs, segs:[{utf8}]}]} -> [{t (seconds), text}], sorted, no blanks.
export function parseJson3(data) {
  const lines = [];
  for (const ev of data?.events || []) {
    if (!Array.isArray(ev.segs) || typeof ev.tStartMs !== 'number') continue;
    const text = ev.segs.map((s) => s.utf8 || '').join('').replace(/\s+/g, ' ').trim();
    if (text) lines.push({ t: Math.round(ev.tStartMs) / 1000, text: text.slice(0, MAX_LINE_CHARS) });
  }
  return lines.sort((a, b) => a.t - b.t);
}

// Index of the last line that started at or before `time` (0 before the first line, -1 if no lines).
export function currentLineIndex(lines, time) {
  if (!lines.length) return -1;
  let lo = 0, hi = lines.length - 1, ans = 0;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lines[mid].t <= time) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

export function fmtTime(s) {
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}

// null when the transcript fits Sai's bounds, else a sentence for the person.
export function transcriptProblem(payload) {
  if (!/^[A-Za-z0-9_-]{11}$/.test(payload?.video_id || '')) return 'This page has no valid video id.';
  if (!Array.isArray(payload.lines) || !payload.lines.length) return 'There is no transcript to send.';
  if (payload.lines.length > MAX_LINES) return `This transcript has ${payload.lines.length} lines. Sai accepts up to ${MAX_LINES}.`;
  if (new TextEncoder().encode(JSON.stringify(payload)).length > MAX_BYTES) return 'This transcript is larger than 400 KB, so Sai cannot store it.';
  return null;
}
