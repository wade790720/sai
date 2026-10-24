// Web anchor helpers (pure, no chrome.*): a W3C TextQuoteSelector plus the page URL.
export const MAX_QUOTE = 500;
export const MAX_CONTEXT = 64;

export const collapse = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();

// selected: the selection text; before/after: page text right around it.
export function buildTextQuoteSelector(selected, before = '', after = '') {
  const exact = collapse(selected);
  if (!exact) return { ok: false, reason: 'Select some text first.' };
  if (exact.length > MAX_QUOTE) {
    return { ok: false, reason: `That passage has ${exact.length} characters. Sai keeps quotes up to ${MAX_QUOTE}. Select a shorter passage.` };
  }
  const prefix = collapse(collapse(before).slice(-MAX_CONTEXT));
  const suffix = collapse(collapse(after).slice(0, MAX_CONTEXT));
  return { ok: true, exact, prefix, suffix };
}

// The page address without its #fragment; null for anything that is not http(s).
export function pageUrl(href) {
  let u;
  try { u = new URL(href); } catch { return null; }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
  u.hash = '';
  return u.href;
}
