// Service worker: the only place that sends captures to Sai. Content scripts ask it by message.
import { callVerified, highlightProblem } from './lib/api.js';
import { DEFAULT_RUNTIME } from './lib/address.js';
import { buildTextQuoteSelector, pageUrl } from './lib/selector.js';
import { transcriptProblem, MAX_META_CHARS } from './lib/captions.js';

const NOT_PAIRED = 'Connect Sai first. Open the Sai extension popup and enter the code from Sai Settings.';
const verified = new Set(); // runtimes that proved the pairing during this service-worker life

// The token stays out of content scripts (Chrome 102+; older Chrome has no setAccessLevel).
chrome.storage.local.setAccessLevel?.({ accessLevel: 'TRUSTED_CONTEXTS' })?.catch?.(() => {});

async function settings() {
  const s = await chrome.storage.local.get(['runtime', 'token']);
  return { runtime: s.runtime || DEFAULT_RUNTIME, token: s.token || null };
}

async function post(path, body) {
  const { runtime, token } = await settings();
  if (!token) {
    openConnectHint();
    return { ok: false, code: 'unpaired', message: NOT_PAIRED };
  }
  const res = await callVerified({ verified, runtime, path, method: 'POST', token, body });
  // 'repair' comes back only after the runtime proved the pairing (see callVerified).
  if (res.code === 'repair') await chrome.storage.local.remove('token');
  return res;
}

function openConnectHint() {
  // openPopup can refuse outside a person gesture; the popup page in a tab is the fallback.
  Promise.resolve().then(() => chrome.action.openPopup()).catch(() => chrome.tabs.create({ url: chrome.runtime.getURL('popup.html') }));
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: 'sai-highlight', title: 'Highlight with Sai', contexts: ['selection'] });
  });
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === 'sai-highlight' && tab?.id != null) startWebCapture(tab.id);
});

// YouTube is a single-page app: a watch page reached from the home page never got the content script.
chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.url?.startsWith('https://www.youtube.com/watch')) {
    chrome.scripting.executeScript({ target: { tabId }, files: ['sticky.js', 'youtube.js'] }).catch(() => {});
  }
});

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return false;
  handle(msg).then(reply, () => reply({ ok: false, message: 'Something went wrong in the extension.' }));
  return true;
});

async function handle(msg) {
  if (msg?.type === 'sai:highlight') {
    const body = { quote: msg.quote, note: msg.note || '', intent: msg.intent, anchor: msg.anchor };
    const problem = highlightProblem(body);
    if (problem) return { ok: false, message: problem };
    return post('/v1/capture/highlight', body);
  }
  if (msg?.type === 'sai:transcript') {
    const p = msg.payload || {};
    const body = {
      video_id: p.video_id,
      title: String(p.title || '').slice(0, MAX_META_CHARS),
      channel: String(p.channel || '').slice(0, MAX_META_CHARS),
      lines: p.lines,
    };
    const problem = transcriptProblem(body);
    if (problem) return { ok: false, message: problem };
    return post('/v1/capture/transcript', body);
  }
  if (msg?.type === 'sai:capture-active-tab') {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return tab?.id != null ? startWebCapture(tab.id) : { ok: false, message: 'No page is open.' };
  }
  return { ok: false, message: 'Unknown request.' };
}

// Runs in the page (activeTab): the selection plus the text right before and after it.
function readSelection() {
  const sel = getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
  const r = sel.getRangeAt(0);
  let scope = r.commonAncestorContainer;
  if (scope.nodeType !== 1) scope = scope.parentElement;
  while (scope && scope !== document.body && (scope.textContent || '').length < 400) scope = scope.parentElement;
  scope = scope || document.body;
  const pre = document.createRange();
  pre.selectNodeContents(scope);
  pre.setEnd(r.startContainer, r.startOffset);
  const post = document.createRange();
  post.selectNodeContents(scope);
  post.setStart(r.endContainer, r.endOffset);
  const b = r.getBoundingClientRect();
  return {
    selected: sel.toString(), before: pre.toString().slice(-300), after: post.toString().slice(0, 300),
    title: document.title, url: location.href, rect: { left: b.left, top: b.top, bottom: b.bottom },
  };
}

async function inPage(tabId, func, args = []) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ['sticky.js'] });
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, func, args });
  return r?.result;
}

const toast = (tabId, message, kind) => inPage(tabId, (m, k) => window.__saiSticky.toast(m, k), [message, kind]);

async function startWebCapture(tabId) {
  try {
    const { token } = await settings();
    if (!token) {
      await toast(tabId, NOT_PAIRED, 'error').catch(() => {});
      openConnectHint();
      return { ok: false, message: NOT_PAIRED };
    }
    const got = await inPage(tabId, readSelection);
    if (!got) {
      await toast(tabId, 'Select the text you want to highlight, then try again.', 'error');
      return { ok: false, message: 'Select text on the page first.' };
    }
    const sel = buildTextQuoteSelector(got.selected, got.before, got.after);
    const url = pageUrl(got.url);
    if (!sel.ok || !url) {
      const message = sel.reason || 'Sai can highlight only http and https pages.';
      await toast(tabId, message, 'error');
      return { ok: false, message };
    }
    const anchor = { kind: 'web', url, exact: sel.exact, prefix: sel.prefix, suffix: sel.suffix, title: String(got.title || '').slice(0, MAX_META_CHARS) };
    await inPage(tabId, (data) => window.__saiSticky.open(data), [{ quote: sel.exact, anchor, rect: got.rect }]);
    return { ok: true };
  } catch {
    // Chrome pages, the Web Store and PDFs refuse script injection.
    return { ok: false, message: 'Chrome does not let extensions highlight this page.' };
  }
}
