// "Sai · transcript" sidebar on youtube.com/watch. Classic content script; safe to inject twice.
(async () => {
  if (window.__saiYt) return;
  window.__saiYt = true;
  const t = (key, ...subs) => chrome.i18n.getMessage(key, subs.map(String)) || key;
  const { videoIdFromUrl, extractPlayerResponse, pickCaptionTrack, json3Url, parseJson3, currentLineIndex, fmtTime, MAX_META_CHARS } =
    await import(chrome.runtime.getURL('lib/captions.js'));
  const { collapse, MAX_QUOTE } = await import(chrome.runtime.getURL('lib/selector.js'));

  const INTENT_COLOR = { INSIGHT: 'var(--i-insight)', DISAGREE: 'var(--i-disagree)', QUESTION: 'var(--i-question)', APPLY: 'var(--i-apply)' };
  const CSS = `
  /* Same values as the Sai Home tokens (--sn-*, --i-*, --sai-font, --sai-mono); --cog is --sai-sem-cognition. */
  :host { all: initial; display: block; margin: 0 0 12px;
    --ink: #e6eaec; --ink-2: rgba(230,234,236,.62); --ink-3: rgba(230,234,236,.38); --line: rgba(255,255,255,.07);
    --hl: #e8c26a; --on-hl: #1d1606; --cog: #9b8cff;
    --i-insight: #e8c26a; --i-disagree: #e08b8b; --i-question: #8fb2ff; --i-apply: #6fd3b8;
    --font: "Inter", ui-sans-serif, system-ui, "Microsoft JhengHei", "PingFang TC", sans-serif;
    --mono: "JetBrains Mono", ui-monospace, monospace; }
  * { box-sizing: border-box; }
  .sheet { display: flex; flex-direction: column; height: min(560px, calc(100vh - 140px)); border-radius: 12px; overflow: hidden; position: relative;
    border: 1px solid color-mix(in srgb, var(--cog) 22%, transparent); background: linear-gradient(180deg, rgba(20,18,34,.97), rgba(10,11,16,.99));
    color: var(--ink); font: 14px/1.5 var(--font); }
  .sheet.min { height: auto; }
  .sheet.min .lines, .sheet.min .foot { display: none; }
  .head { display: flex; align-items: center; gap: 8px; padding: 12px 16px; font-size: 13px; font-weight: 500; border-bottom: 1px solid rgba(255,255,255,.07); }
  .orb { width: 9px; height: 9px; border-radius: 2px; background: var(--hl); transform: rotate(45deg); box-shadow: 0 0 8px color-mix(in srgb, var(--hl) 70%, transparent); }
  .head em { margin-left: auto; font: normal 500 9.5px ui-monospace, "JetBrains Mono", monospace; color: var(--hl); letter-spacing: .08em; text-transform: uppercase; }
  .icon { background: none; border: 0; color: var(--ink-2); cursor: pointer; font-size: 15px; line-height: 1; padding: 2px 4px; border-radius: 6px; }
  .icon:hover { color: var(--ink); }
  .lines { position: relative; flex: 1; overflow: auto; padding: 8px 8px 20px; scrollbar-width: thin; scrollbar-color: rgba(255,255,255,.1) transparent; }
  .msg { padding: 16px; color: var(--ink-2); font-size: 13px; }
  .msg button { margin-top: 8px; }
  .line { display: grid; grid-template-columns: 52px 1fr 12px; gap: 8px; padding: 8px; border-radius: 8px; transition: background 250ms ease; }
  .line.active { background: color-mix(in srgb, var(--cog) 10%, transparent); }
  .ts { all: unset; cursor: pointer; font: 11px var(--mono); color: var(--ink-3); padding-top: 3px; }
  .ts:hover, .ts:focus-visible { color: var(--ink); }
  .tx { font-size: 14px; line-height: 1.6; color: rgba(230,234,236,.78); user-select: text; }
  .line.active .tx { color: var(--ink); }
  .pins { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
  .pin { width: 10px; height: 10px; border-radius: 3px 50% 50% 50%; transform: rotate(45deg); background: var(--m); box-shadow: 0 0 8px var(--m); }
  .line.marked .tx { background: linear-gradient(transparent 62%, color-mix(in srgb, var(--hl) 22%, transparent) 62%); }
  .foot { padding: 10px 16px 12px; border-top: 1px solid var(--line); font-size: 11.5px; color: rgba(230,234,236,.45); }
  .foot p { margin: 0 0 8px; }
  .send-row { display: flex; align-items: center; gap: 10px; }
  .btn { font: inherit; font-size: 12.5px; padding: 6px 12px; border-radius: 8px; cursor: pointer; border: 1px solid color-mix(in srgb, var(--hl) 45%, transparent); background: none; color: var(--ink); }
  .btn:hover { border-color: var(--hl); }
  .btn:disabled { opacity: .5; cursor: default; }
  .send-state { font-size: 11.5px; }
  .hl { position: absolute; z-index: 2; display: none; align-items: center; gap: 7px; font: inherit; font-size: 12px; font-weight: 600; padding: 6px 10px;
    border-radius: 8px; border: 0; background: var(--hl); color: var(--on-hl); cursor: pointer; box-shadow: 0 8px 24px -6px rgba(0,0,0,.7); }
  .hl i { width: 8px; height: 8px; border-radius: 2px; background: var(--on-hl); transform: rotate(45deg); }
  button:focus-visible { outline: 2px solid var(--hl); outline-offset: 2px; }
  @media (prefers-reduced-motion: reduce) { .line { transition: none; } }
  `;

  let s = null; // { id, host, root, sheet, list, lines, rows, active, meta, hlBtn, pending }

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  const video = () => document.querySelector('#movie_player video') || document.querySelector('video');

  async function waitFor(selector, ms = 15000) {
    const end = Date.now() + ms;
    while (Date.now() < end) {
      const n = document.querySelector(selector);
      if (n) return n;
      await new Promise((r) => setTimeout(r, 400));
    }
    return null;
  }

  function unmount() { s?.host.remove(); s = null; }

  async function mount() {
    const id = videoIdFromUrl(location.href);
    if (!id) return unmount();
    if (s?.id === id && s.host.isConnected) return;
    unmount();
    const host = document.createElement('sai-transcript');
    const root = host.attachShadow({ mode: 'closed' });
    const style = el('style');
    style.textContent = CSS;
    const sheet = el('section', 'sheet');
    sheet.setAttribute('aria-label', t('yt_label'));
    const head = el('div', 'head');
    const min = el('button', 'icon', '–');
    min.type = 'button';
    min.title = t('yt_collapseTitle');
    min.setAttribute('aria-label', t('yt_collapse'));
    min.addEventListener('click', () => {
      const m = sheet.classList.toggle('min');
      min.textContent = m ? '+' : '–';
      min.setAttribute('aria-label', m ? t('yt_expand') : t('yt_collapse'));
    });
    head.append(el('span', 'orb'), el('span', null, t('yt_head')), el('em', null, t('yt_local')), min);
    const list = el('div', 'lines');
    const hlBtn = el('button', 'hl');
    hlBtn.type = 'button';
    hlBtn.append(el('i'), document.createTextNode(t('yt_highlight')));
    const foot = el('div', 'foot');
    foot.append(el('p', null, t('yt_selectHint')));
    const sendRow = el('div', 'send-row');
    const send = el('button', 'btn', t('yt_send'));
    send.type = 'button';
    send.disabled = true;
    const sendState = el('span', 'send-state', t('yt_storedLocal'));
    sendState.setAttribute('role', 'status');
    sendRow.append(send, sendState);
    foot.append(sendRow);
    sheet.append(head, list, foot, hlBtn);
    root.append(style, sheet);
    s = { id, host, root, sheet, list, lines: [], rows: [], active: -1, meta: {}, hlBtn, pending: null };

    list.addEventListener('mouseup', () => setTimeout(onSelect, 0));
    list.addEventListener('click', (e) => {
      const ts = e.target.closest?.('.ts');
      const v = video();
      if (ts && v) v.currentTime = Number(ts.dataset.t);
    });
    hlBtn.addEventListener('mousedown', (e) => e.preventDefault());
    hlBtn.addEventListener('click', openSticky);
    send.addEventListener('click', () => sendTranscript(send, sendState));

    const column = await waitFor('#secondary');
    if (s?.host !== host) return; // navigated away while waiting
    if (column) column.prepend(host);
    else {
      host.style.cssText = 'position:fixed;right:16px;top:72px;width:380px;z-index:2000;';
      document.documentElement.append(host);
    }
    load(id, send);
  }

  function message(text, retry) {
    s.list.replaceChildren();
    const m = el('div', 'msg', text);
    if (retry) {
      const b = el('button', 'btn', t('yt_tryAgain'));
      b.type = 'button';
      b.addEventListener('click', retry);
      m.append(el('br'), b);
    }
    s.list.append(m);
  }

  async function load(id, send) {
    const mine = s;
    const stale = () => s !== mine;
    message(t('yt_loading'));
    try {
      // The watch HTML carries the player response, also after in-app navigation (the page's own copy can be stale).
      const html = await (await fetch(`/watch?v=${encodeURIComponent(id)}`, { credentials: 'same-origin' })).text();
      if (stale()) return;
      const pr = extractPlayerResponse(html);
      if (!pr) return message(t('yt_cantRead'), () => load(id, send));
      s.meta = { title: String(pr.videoDetails?.title || '').slice(0, MAX_META_CHARS), channel: String(pr.videoDetails?.author || '').slice(0, MAX_META_CHARS) };
      const track = pickCaptionTrack(pr.captions?.playerCaptionsTracklistRenderer?.captionTracks, navigator.language);
      if (!track) return message(t('yt_noCaptions'));
      const url = json3Url(track.baseUrl);
      if (!url) return message(t('yt_notYoutube'));
      const body = await (await fetch(url, { credentials: 'same-origin' })).text();
      if (stale()) return;
      const lines = body ? parseJson3(JSON.parse(body)) : [];
      if (!lines.length) return message(t('yt_noText'), () => load(id, send));
      render(lines);
      send.disabled = false;
    } catch {
      if (!stale()) message(t('yt_loadFailed'), () => load(id, send));
    }
  }

  function render(lines) {
    s.lines = lines;
    s.list.replaceChildren();
    s.rows = lines.map((l, i) => {
      const row = el('div', 'line');
      row.dataset.i = String(i);
      const ts = el('button', 'ts', fmtTime(l.t));
      ts.type = 'button';
      ts.dataset.t = String(l.t);
      ts.setAttribute('aria-label', t('yt_playFrom', fmtTime(l.t)));
      row.append(ts, el('span', 'tx', l.text), el('span', 'pins'));
      return row;
    });
    s.list.append(...s.rows);
    s.active = -1;
    onTime();
  }

  function onTime() {
    if (!s?.rows.length) return;
    const v = video();
    if (!v) return;
    const i = currentLineIndex(s.lines, v.currentTime);
    if (i === s.active) return;
    s.rows[s.active]?.classList.remove('active');
    s.rows[i].classList.add('active');
    s.active = i;
    // Scroll only the list, never the page, and only when the line left the view.
    const row = s.rows[i], list = s.list;
    if (row.offsetTop < list.scrollTop || row.offsetTop + row.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = row.offsetTop - list.clientHeight / 3;
    }
  }
  document.addEventListener('timeupdate', onTime, true); // timeupdate does not bubble; capture sees it.

  function lineOf(node) {
    const e = node?.nodeType === 1 ? node : node?.parentElement;
    const row = e?.closest?.('.line');
    return row ? Number(row.dataset.i) : -1;
  }

  function onSelect() {
    if (!s) return;
    // Chrome exposes selections inside a shadow root through the root itself.
    const sel = s.root.getSelection ? s.root.getSelection() : getSelection();
    const text = sel && !sel.isCollapsed ? collapse(sel.toString()) : '';
    const a = text ? lineOf(sel.anchorNode) : -1, b = text ? lineOf(sel.focusNode) : -1;
    if (a < 0 || b < 0) { s.hlBtn.style.display = 'none'; s.pending = null; return; }
    const first = Math.min(a, b), last = Math.max(a, b);
    const rect = sel.getRangeAt(0).getBoundingClientRect();
    const box = s.sheet.getBoundingClientRect();
    s.pending = { text, first, last, rect: { left: rect.left, top: rect.top, bottom: rect.bottom } };
    s.hlBtn.style.display = 'flex';
    s.hlBtn.style.left = `${Math.max(8, Math.min(rect.left - box.left, box.width - 110))}px`;
    s.hlBtn.style.top = `${rect.bottom - box.top + 6}px`;
  }

  function openSticky() {
    const p = s?.pending;
    s.hlBtn.style.display = 'none';
    if (!p) return;
    if (p.text.length > MAX_QUOTE) {
      window.__saiSticky.toast(t('sel_tooLong', p.text.length, MAX_QUOTE), 'error');
      return;
    }
    const anchor = { kind: 'video', source_ref: `youtube:${s.id}`, t_start: s.lines[p.first].t };
    if (s.lines[p.last + 1]) anchor.t_end = s.lines[p.last + 1].t;
    const rows = s.rows;
    window.__saiSticky.open({
      quote: p.text, anchor, rect: p.rect,
      onSaved: (intent) => {
        const pin = el('span', 'pin');
        pin.style.setProperty('--m', INTENT_COLOR[intent]);
        pin.title = t(`intent_${intent}`);
        rows[p.first].classList.add('marked');
        rows[p.first].querySelector('.pins').append(pin);
      },
    });
  }

  async function sendTranscript(btn, state) {
    btn.disabled = true;
    state.textContent = t('yt_sending');
    let res;
    try {
      res = await chrome.runtime.sendMessage({ type: 'sai:transcript', payload: { video_id: s.id, ...s.meta, lines: s.lines } });
    } catch {
      res = { ok: false, message: t('ext_updated') };
    }
    state.textContent = res?.ok ? t('yt_sent') : res?.message || t('yt_storeFailed');
    btn.disabled = false;
    if (!res?.ok) window.__saiSticky.toast(state.textContent, 'error');
  }

  document.addEventListener('yt-navigate-finish', mount);
  mount();
})();
