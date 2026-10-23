// "Sai · transcript" sidebar on youtube.com/watch. Classic content script; safe to inject twice.
(async () => {
  if (window.__saiYt) return;
  window.__saiYt = true;
  const { videoIdFromUrl, extractPlayerResponse, pickCaptionTrack, json3Url, parseJson3, currentLineIndex, fmtTime, MAX_META_CHARS } =
    await import(chrome.runtime.getURL('lib/captions.js'));
  const { collapse, MAX_QUOTE } = await import(chrome.runtime.getURL('lib/selector.js'));

  const INTENT_COLOR = { INSIGHT: '#e8c26a', DISAGREE: '#e08b8b', QUESTION: '#8fb2ff', APPLY: '#6fd3b8' };
  const CSS = `
  :host { all: initial; display: block; margin: 0 0 12px; }
  * { box-sizing: border-box; }
  .sheet { display: flex; flex-direction: column; height: min(560px, calc(100vh - 140px)); border-radius: 12px; overflow: hidden; position: relative;
    border: 1px solid rgba(169,155,255,.22); background: linear-gradient(180deg, rgba(20,18,34,.97), rgba(10,11,16,.99));
    color: #e6eaec; font: 14px/1.5 Roboto, system-ui, -apple-system, "Segoe UI", sans-serif; }
  .sheet.min { height: auto; }
  .sheet.min .lines, .sheet.min .foot { display: none; }
  .head { display: flex; align-items: center; gap: 8px; padding: 12px 16px; font-size: 13px; font-weight: 500; border-bottom: 1px solid rgba(255,255,255,.07); }
  .orb { width: 9px; height: 9px; border-radius: 2px; background: #e8c26a; transform: rotate(45deg); box-shadow: 0 0 8px rgba(232,194,106,.7); }
  .head em { margin-left: auto; font: normal 500 9.5px ui-monospace, "JetBrains Mono", monospace; color: #e8c26a; letter-spacing: .08em; text-transform: uppercase; }
  .icon { background: none; border: 0; color: rgba(230,234,236,.62); cursor: pointer; font-size: 15px; line-height: 1; padding: 2px 4px; border-radius: 6px; }
  .icon:hover { color: #fff; }
  .lines { position: relative; flex: 1; overflow: auto; padding: 8px 8px 20px; scrollbar-width: thin; scrollbar-color: rgba(255,255,255,.1) transparent; }
  .msg { padding: 16px; color: rgba(230,234,236,.62); font-size: 13px; }
  .msg button { margin-top: 8px; }
  .line { display: grid; grid-template-columns: 52px 1fr 12px; gap: 8px; padding: 8px; border-radius: 8px; transition: background 250ms ease; }
  .line.active { background: rgba(169,155,255,.1); }
  .ts { all: unset; cursor: pointer; font: 11px ui-monospace, "JetBrains Mono", monospace; color: rgba(230,234,236,.38); padding-top: 3px; }
  .ts:hover, .ts:focus-visible { color: #fff; }
  .tx { font-size: 14px; line-height: 1.6; color: rgba(230,234,236,.78); user-select: text; }
  .line.active .tx { color: #fff; }
  .pins { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
  .pin { width: 10px; height: 10px; border-radius: 3px 50% 50% 50%; transform: rotate(45deg); background: var(--m); box-shadow: 0 0 8px var(--m); }
  .line.marked .tx { background: linear-gradient(transparent 62%, rgba(232,194,106,.22) 62%); }
  .foot { padding: 10px 16px 12px; border-top: 1px solid rgba(255,255,255,.07); font-size: 11.5px; color: rgba(230,234,236,.45); }
  .foot p { margin: 0 0 8px; }
  .send-row { display: flex; align-items: center; gap: 10px; }
  .btn { font: inherit; font-size: 12.5px; padding: 6px 12px; border-radius: 8px; cursor: pointer; border: 1px solid rgba(232,194,106,.45); background: none; color: #e6eaec; }
  .btn:hover { border-color: #e8c26a; }
  .btn:disabled { opacity: .5; cursor: default; }
  .send-state { font-size: 11.5px; }
  .hl { position: absolute; z-index: 2; display: none; align-items: center; gap: 7px; font: inherit; font-size: 12px; font-weight: 600; padding: 6px 10px;
    border-radius: 8px; border: 0; background: #e8c26a; color: #1d1606; cursor: pointer; box-shadow: 0 8px 24px -6px rgba(0,0,0,.7); }
  .hl i { width: 8px; height: 8px; border-radius: 2px; background: #1d1606; transform: rotate(45deg); }
  button:focus-visible { outline: 2px solid #e8c26a; outline-offset: 2px; }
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
    sheet.setAttribute('aria-label', 'Sai transcript');
    const head = el('div', 'head');
    const min = el('button', 'icon', '–');
    min.type = 'button';
    min.title = 'Collapse';
    min.setAttribute('aria-label', 'Collapse the Sai transcript');
    min.addEventListener('click', () => {
      const m = sheet.classList.toggle('min');
      min.textContent = m ? '+' : '–';
      min.setAttribute('aria-label', m ? 'Expand the Sai transcript' : 'Collapse the Sai transcript');
    });
    head.append(el('span', 'orb'), el('span', null, 'Sai · transcript'), el('em', null, 'local'), min);
    const list = el('div', 'lines');
    const hlBtn = el('button', 'hl');
    hlBtn.type = 'button';
    hlBtn.append(el('i'), document.createTextNode('Highlight'));
    const foot = el('div', 'foot');
    foot.append(el('p', null, 'Select transcript text to highlight it in Sai.'));
    const sendRow = el('div', 'send-row');
    const send = el('button', 'btn', 'Send transcript to Sai');
    send.type = 'button';
    send.disabled = true;
    const sendState = el('span', 'send-state', 'Stored in your Sai on this computer. Not shared.');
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
      const b = el('button', 'btn', 'Try again');
      b.type = 'button';
      b.addEventListener('click', retry);
      m.append(el('br'), b);
    }
    s.list.append(m);
  }

  async function load(id, send) {
    const mine = s;
    const stale = () => s !== mine;
    message('Loading captions…');
    try {
      // The watch HTML carries the player response, also after in-app navigation (the page's own copy can be stale).
      const html = await (await fetch(`/watch?v=${encodeURIComponent(id)}`, { credentials: 'same-origin' })).text();
      if (stale()) return;
      const pr = extractPlayerResponse(html);
      if (!pr) return message('Sai could not read this video page. YouTube may have changed its layout.', () => load(id, send));
      s.meta = { title: String(pr.videoDetails?.title || '').slice(0, MAX_META_CHARS), channel: String(pr.videoDetails?.author || '').slice(0, MAX_META_CHARS) };
      const track = pickCaptionTrack(pr.captions?.playerCaptionsTracklistRenderer?.captionTracks, navigator.language);
      if (!track) return message('This video has no captions, so there is no transcript to show.');
      const url = json3Url(track.baseUrl);
      if (!url) return message('The caption address is not on youtube.com, so Sai did not open it.');
      const body = await (await fetch(url, { credentials: 'same-origin' })).text();
      if (stale()) return;
      const lines = body ? parseJson3(JSON.parse(body)) : [];
      if (!lines.length) return message('YouTube did not send the caption text to the extension for this video.', () => load(id, send));
      render(lines);
      send.disabled = false;
    } catch {
      if (!stale()) message('Sai could not load the captions for this video.', () => load(id, send));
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
      ts.setAttribute('aria-label', `Play from ${fmtTime(l.t)}`);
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
      window.__saiSticky.toast(`That passage has ${p.text.length} characters. Sai keeps quotes up to ${MAX_QUOTE}. Select a shorter passage.`, 'error');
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
        pin.title = intent.toLowerCase();
        rows[p.first].classList.add('marked');
        rows[p.first].querySelector('.pins').append(pin);
      },
    });
  }

  async function sendTranscript(btn, state) {
    btn.disabled = true;
    state.textContent = 'Sending…';
    let res;
    try {
      res = await chrome.runtime.sendMessage({ type: 'sai:transcript', payload: { video_id: s.id, ...s.meta, lines: s.lines } });
    } catch {
      res = { ok: false, message: 'The extension was updated. Reload this page and try again.' };
    }
    state.textContent = res?.ok ? 'Sent. Stored in your Sai on this computer.' : res?.message || 'Sai could not store the transcript.';
    btn.disabled = false;
    if (!res?.ok) window.__saiSticky.toast(state.textContent, 'error');
  }

  document.addEventListener('yt-navigate-finish', mount);
  mount();
})();
