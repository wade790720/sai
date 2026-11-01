import { callRuntime, callVerified } from './lib/api.js';
import { DEFAULT_RUNTIME } from './lib/address.js';
import { t, localize } from './lib/i18n.js';

localize();

const $ = (id) => document.getElementById(id);
const say = (text) => { $('msg').textContent = text || ''; };
const verified = new Set(); // runtimes that proved the pairing while this popup is open

async function settings() {
  const s = await chrome.storage.local.get(['runtime', 'token']);
  return { runtime: s.runtime || DEFAULT_RUNTIME, token: s.token || null };
}

function show(paired, label) {
  $('unpaired').hidden = paired;
  $('paired').hidden = !paired;
  $('state').textContent = label;
}

async function refresh() {
  const { runtime, token } = await settings();
  $('runtime').textContent = runtime;
  if (!token) { show(false, t('state_notConnected')); $('code').focus(); return; }
  show(true, t('state_checking'));
  const res = await callVerified({ verified, runtime, path: '/v1/capture/status', token, timeoutMs: 4000 });
  if (res.ok) {
    const d = res.data || {};
    const ws = d.workspace_label || d.workspace?.label || d.label;
    show(true, t('state_connected'));
    $('workspace').textContent = ws ? t('popup_connectedTo', ws) : t('popup_connectedSai');
  } else if (res.code === 'repair') {
    await chrome.storage.local.remove('token');
    show(false, t('state_notConnected'));
    say(res.message);
  } else if (res.code === 'unverified') {
    // Keep the token: this may be another program on the port, not the Sai we paired with.
    show(true, t('state_notVerified'));
    $('workspace').textContent = '';
    say(res.message);
  } else {
    show(true, t('state_offline'));
    $('workspace').textContent = '';
    say(res.message);
  }
}

$('pair').addEventListener('submit', async (e) => {
  e.preventDefault();
  const code = $('code').value.trim();
  if (!/^\d{6}$/.test(code)) return say(t('popup_needSixDigits'));
  say(t('popup_connecting'));
  const { runtime } = await settings();
  const res = await callRuntime({
    runtime, path: '/v1/capture/pair/complete', method: 'POST',
    body: { code, extension_origin: chrome.runtime.getURL('').slice(0, -1) },
  });
  if (res.ok && typeof res.data?.token === 'string') {
    await chrome.storage.local.set({ token: res.data.token });
    $('code').value = '';
    say('');
    return refresh();
  }
  // On this route 401 means a wrong or expired code, not a lost connection.
  say(res.code === 'repair' ? t('popup_codeWrong') : res.message || t('popup_noConnection'));
});

$('disconnect').addEventListener('click', async () => {
  await chrome.storage.local.remove('token');
  say(t('popup_disconnected'));
  refresh();
});

$('capture').addEventListener('click', async () => {
  const res = await chrome.runtime.sendMessage({ type: 'sai:capture-active-tab' });
  if (res?.ok) window.close();
  else say(res?.message);
});

$('options').addEventListener('click', (e) => { e.preventDefault(); chrome.runtime.openOptionsPage(); });

refresh();
