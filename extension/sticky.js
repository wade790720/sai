// Shared in-page UI: the sticky note (note + intent) and toasts. Classic script; safe to inject twice.
(() => {
  if (window.__saiSticky) return;
  const t = (key, ...subs) => chrome.i18n.getMessage(key, subs.map(String)) || key;

  const INTENTS = [
    ['INSIGHT', t('intent_INSIGHT'), 'var(--i-insight)'],
    ['DISAGREE', t('intent_DISAGREE'), 'var(--i-disagree)'],
    ['QUESTION', t('intent_QUESTION'), 'var(--i-question)'],
    ['APPLY', t('intent_APPLY'), 'var(--i-apply)'],
  ];

  const CSS = `
  /* Same values as the Sai Home tokens (--sn-*, --i-*, --sai-font) and the Sai highlight card. */
  :host { all: initial; --ink: #e6eaec; --ink-2: rgba(230,234,236,.62); --ink-3: rgba(230,234,236,.38); --line: rgba(255,255,255,.07);
    --hl: #e8c26a; --on-hl: #1d1606; --card: rgba(18,16,10,.97); --quote: #f3e6c4;
    --i-insight: #e8c26a; --i-disagree: #e08b8b; --i-question: #8fb2ff; --i-apply: #6fd3b8;
    --font: "Inter", ui-sans-serif, system-ui, "Microsoft JhengHei", "PingFang TC", sans-serif; }
  * { box-sizing: border-box; }
  .sticky { position: fixed; z-index: 2147483647; width: 360px; max-width: calc(100vw - 24px); padding: 12px 14px;
    border-radius: 14px; background: var(--card); border: 1px solid color-mix(in srgb, var(--hl) 38%, transparent);
    box-shadow: 0 24px 70px -14px rgba(0,0,0,.85), 0 0 0 1px rgba(0,0,0,.4); color: var(--ink);
    font: 13px/1.45 var(--font); animation: in 240ms cubic-bezier(.22,1,.36,1) both; }
  @keyframes in { from { opacity: 0; transform: translateY(8px); } }
  @media (prefers-reduced-motion: reduce) { .sticky, .toast { animation: none; } }
  .head { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--ink-2); }
  .pen { width: 9px; height: 9px; border-radius: 2px; background: var(--hl); transform: rotate(45deg); flex: none; }
  blockquote { margin: 8px 0; font-size: 12.5px; font-style: italic; line-height: 1.45; color: var(--quote);
    border-left: 2px solid var(--hl); padding-left: 10px; max-height: 4.4em; overflow: hidden; }
  textarea { display: block; width: 100%; font: inherit; font-size: 13.5px; line-height: 1.5; min-height: 52px; resize: vertical;
    padding: 8px 10px; border-radius: 8px; background: rgba(255,255,255,.04); border: 1px solid var(--line); color: var(--ink); outline: none; }
  textarea:focus { border-color: color-mix(in srgb, var(--hl) 50%, transparent); }
  textarea::placeholder { color: var(--ink-3); }
  .intents { display: flex; gap: 4px; margin-top: 8px; }
  .intents button { flex: 1; display: flex; align-items: center; justify-content: center; gap: 6px; font: inherit; font-size: 11.5px;
    color: var(--ink-2); padding: 6px 4px; border-radius: 7px; border: 1px solid var(--line); background: none; cursor: pointer; }
  .intents button i { width: 7px; height: 7px; border-radius: 50%; background: var(--m); }
  .intents button:hover { color: var(--ink); }
  .intents button[aria-pressed="true"] { color: var(--ink); border-color: color-mix(in srgb, var(--m) 60%, transparent); background: color-mix(in srgb, var(--m) 12%, transparent); }
  .row { display: flex; align-items: center; gap: 8px; margin-top: 10px; }
  .err { flex: 1; font-size: 11.5px; color: var(--i-disagree); }
  .act { font: inherit; font-size: 12.5px; padding: 6px 12px; border-radius: 8px; cursor: pointer; border: 1px solid rgba(255,255,255,.12); background: none; color: var(--ink); }
  .act.primary { background: var(--hl); color: var(--on-hl); border-color: transparent; font-weight: 600; }
  .act:disabled { opacity: .55; cursor: default; }
  button:focus-visible, textarea:focus-visible { outline: 2px solid var(--hl); outline-offset: 2px; }
  .toasts { position: fixed; z-index: 2147483647; right: 16px; bottom: 16px; display: flex; flex-direction: column; gap: 8px; align-items: flex-end; }
  .toast { max-width: 340px; padding: 10px 14px; border-radius: 10px; background: var(--card); color: var(--ink);
    border: 1px solid color-mix(in srgb, var(--hl) 38%, transparent); font: 13px/1.4 var(--font); animation: in 200ms ease both; }
  .toast.error { border-color: color-mix(in srgb, var(--i-disagree) 60%, transparent); }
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
    card.setAttribute('aria-label', t('sticky_title'));
    const head = el('div', 'head');
    head.append(el('span', 'pen'), el('span', null, t('sticky_title')));
    const note = el('textarea');
    note.placeholder = t('sticky_notePlaceholder');
    note.maxLength = 2000;
    note.setAttribute('aria-label', t('sticky_noteLabel'));
    const chips = el('div', 'intents');
    chips.setAttribute('role', 'group');
    chips.setAttribute('aria-label', t('sticky_intentLabel'));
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
    const cancel = el('button', 'act', t('sticky_cancel'));
    const save = el('button', 'act primary', t('sticky_save'));
    cancel.type = save.type = 'button';
    cancel.addEventListener('click', close);
    save.addEventListener('click', async () => {
      save.disabled = true;
      err.textContent = '';
      let res;
      try {
        res = await chrome.runtime.sendMessage({ type: 'sai:highlight', quote, note: note.value.trim(), intent, anchor });
      } catch {
        res = { ok: false, message: t('ext_updated') };
      }
      save.disabled = false;
      if (res?.ok) {
        close();
        toast(t('sticky_saved'));
        onSaved?.(intent);
      } else {
        // Keep the card open so the note is not lost.
        err.textContent = res?.message || t('sticky_failed');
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
