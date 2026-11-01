import { DEFAULT_RUNTIME, parseRuntimeAddress } from './lib/address.js';
import { t, localize } from './lib/i18n.js';

localize();

const $ = (id) => document.getElementById(id);

async function save(input) {
  const r = parseRuntimeAddress(input);
  if (!r.ok) { $('msg').textContent = r.reason; return; }
  const { runtime } = await chrome.storage.local.get('runtime');
  if ((runtime || DEFAULT_RUNTIME) === r.origin) { $('msg').textContent = t('options_noChange'); return; }
  // The default address is in the manifest; another loopback port needs the person's grant.
  if (r.origin !== DEFAULT_RUNTIME && !(await chrome.permissions.request({ origins: [`${r.origin}/*`] }))) {
    $('msg').textContent = t('options_denied');
    return;
  }
  await chrome.storage.local.set({ runtime: r.origin });
  await chrome.storage.local.remove('token');
  $('runtime').value = r.origin;
  $('msg').textContent = t('options_saved', r.origin);
}

$('form').addEventListener('submit', (e) => { e.preventDefault(); save($('runtime').value); });
$('reset').addEventListener('click', () => save(DEFAULT_RUNTIME));
chrome.storage.local.get('runtime').then(({ runtime }) => { $('runtime').value = runtime || DEFAULT_RUNTIME; });
