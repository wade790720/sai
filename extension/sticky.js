// Shared in-page UI: the sticky note (note + intent) and toasts. Classic script; safe to inject twice.
(() => {
  if (window.__saiSticky) return;

  const INTENTS = [
    ['INSIGHT', 'Insight', '#e8c26a'],
    ['DISAGREE', 'Disagree', '#e08b8b'],
    ['QUESTION', 'Question', '#8fb2ff'],
    ['APPLY', 'Apply', '#6fd3b8'],
  ];

  const CSS = `
  :host { all: initial; }
  * { box-sizing: border-box; }
  .sticky { position: fixed; z-index: 2147483647; width: 360px; max-width: calc(100vw - 24px); padding: 12px 14px;
    border-radius: 14px; background: rgba(18, 16, 10, 0.97); border: 1px solid rgba(232, 194, 106, 0.38);
    box-shadow: 0 24px 70px -14px rgba(0,0,0,.85), 0 0 0 1px rgba(0,0,0,.4); color: #e6eaec;
    font: 13px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; animation: in 240ms cubic-bezier(.22,1,.36,1) both; }
  @keyframes in { from { opacity: 0; transform: translateY(8px); } }
  @media (prefers-reduced-motion: reduce) { .sticky, .toast { animation: none; } }
  .head { display: flex; align-items: center; gap: 8px; font-size: 12px; color: rgba(230,234,236,.62); }
  .pen { width: 9px; height: 9px; border-radius: 2px; background: #e8c26a; transform: rotate(45deg); flex: none; }
  blockquote { margin: 8px 0; font-size: 12.5px; font-style: italic; line-height: 1.45; color: #f3e6c4;
    border-left: 2px solid #e8c26a; padding-left: 10px; max-height: 4.4em; overflow: hidden; }
  textarea { display: block; width: 100%; font: inherit; font-size: 13.5px; line-height: 1.5; min-height: 52px; resize: vertical;
    padding: 8px 10px; border-radius: 8px; background: rgba(255,255,255,.04); border: 1px solid rgba(255,255,255,.08); color: #fff; outline: none; }
  textarea:focus { border-color: rgba(232,194,106,.5); }
  textarea::placeholder { color: rgba(230,234,236,.38); }
  .intents { display: flex; gap: 4px; margin-top: 8px; }
  .intents button { flex: 1; display: flex; align-items: center; justify-content: center; gap: 6px; font: inherit; font-size: 11.5px;
    color: rgba(230,234,236,.62); padding: 6px 4px; border-radius: 7px; border: 1px solid rgba(255,255,255,.07); background: none; cursor: pointer; }
  .intents button i { width: 7px; height: 7px; border-radius: 50%; background: var(--m); }
  .intents button:hover { color: #fff; }
  .intents button[aria-pressed="true"] { color: #fff; border-color: color-mix(in srgb, var(--m) 60%, transparent); background: color-mix(in srgb, var(--m) 12%, transparent); }
  .row { display: flex; align-items: center; gap: 8px; margin-top: 10px; }
  .err { flex: 1; font-size: 11.5px; color: #e08b8b; }
  .act { font: inherit; font-size: 12.5px; padding: 6px 12px; border-radius: 8px; cursor: pointer; border: 1px solid rgba(255,255,255,.12); background: none; color: #e6eaec; }
  .act.primary { background: #e8c26a; color: #1d1606; border-color: transparent; font-weight: 600; }
  .act:disabled { opacity: .55; cursor: default; }
  button:focus-visible, textarea:focus-visible { outline: 2px solid #e8c26a; outline-offset: 2px; }
  .toasts { position: fixed; z-index: 2147483647; right: 16px; bottom: 16px; display: flex; flex-direction: column; gap: 8px; align-items: flex-end; }
  .toast { max-width: 340px; padding: 10px 14px; border-radius: 10px; background: rgba(18,16,10,.97); color: #e6eaec;
    border: 1px solid rgba(232,194,106,.38); font: 13px/1.4 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; animation: in 200ms ease both; }
  .toast.error { border-color: rgba(224,139,139,.6); }
  `;

  let host, root, toasts, current;

  function ensure() {
    if (host?.isConnected) return root;
    host = document.createElement('sai-capture-ui');
    root = host.attachShadow({ mode: 'closed' });
    const style = document.createElement('style');
    style.textContent = CSS;
    toasts = el('div', 'toasts');
    root.append(style, toasts);
    // Keep page shortcuts (YouTube's k/j/l/f, space) from firing while the person types.
    for (const t of ['keydown', 'keyup', 'keypress']) root.addEventListener(t, (e) => e.stopPropagation());
    document.documentElement.append(host);
    return root;
  }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function toast(message, kind = 'ok') {
    ensure();
    const t = el('div', `toast ${kind}`, message);
    t.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    toasts.append(t);
    setTimeout(() => t.remove(), kind === 'error' ? 7000 : 3500);
  }

  function close() { current?.remove(); current = null; }

  // quote: text shown; anchor: sent as is; rect: viewport box of the selection; onSaved(intent).
  function open({ quote, anchor, rect, onSaved }) {
    ensure();
    close();
    let intent = 'INSIGHT';
    const card = el('div', 'sticky');
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-label', 'Highlight with Sai');
    const head = el('div', 'head');
    head.append(el('span', 'pen'), el('span', null, 'Highlight with Sai'));
    const note = el('textarea');
    note.placeholder = 'Why does this matter to you? (optional)';
    note.maxLength = 2000;
    note.setAttribute('aria-label', 'Your note');
    const chips = el('div', 'intents');
    chips.setAttribute('role', 'group');
    chips.setAttribute('aria-label', 'Intent');
    for (const [value, label, color] of INTENTS) {
      const b = el('button');
      b.type = 'button';
      b.style.setProperty('--m', color);
      b.append(el('i'), document.createTextNode(label));
      b.setAttribute('aria-pressed', String(value === intent));
      b.addEventListener('click', () => {
        intent = value;
        for (const c of chips.children) c.setAttribute('aria-pressed', String(c === b));
      });
      chips.append(b);
    }
    const err = el('span', 'err');
    err.setAttribute('role', 'alert');
    const cancel = el('button', 'act', 'Cancel');
    const save = el('button', 'act primary', 'Save');
    cancel.type = save.type = 'button';
    cancel.addEventListener('click', close);
    save.addEventListener('click', async () => {
      save.disabled = true;
      err.textContent = '';
      let res;
      try {
        res = await chrome.runtime.sendMessage({ type: 'sai:highlight', quote, note: note.value.trim(), intent, anchor });
      } catch {
        res = { ok: false, message: 'The extension was updated. Reload this page and try again.' };
      }
      save.disabled = false;
      if (res?.ok) {
        close();
        toast('Saved to Sai.');
        onSaved?.(intent);
      } else {
        // Keep the card open so the note is not lost.
        err.textContent = res?.message || 'Sai could not save this.';
        if (['unpaired', 'repair', 'unverified'].includes(res?.code)) toast(res.message, 'error');
      }
    });
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') close();
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) save.click();
    });
    const row = el('div', 'row');
    row.append(err, cancel, save);
    card.append(head, el('blockquote', null, quote), note, chips, row);
    root.append(card);

    const r = rect || { left: innerWidth / 2 - 180, top: innerHeight / 2, bottom: innerHeight / 2 };
    const w = card.offsetWidth, h = card.offsetHeight;
    card.style.left = `${Math.max(12, Math.min(r.left, innerWidth - w - 12))}px`;
    card.style.top = `${r.bottom + 8 + h < innerHeight ? r.bottom + 8 : Math.max(12, r.top - h - 8)}px`;
    current = card;
    note.focus();
  }

  window.__saiSticky = { open, toast, close };
})();
