import { DEFAULT_RUNTIME, parseRuntimeAddress } from './lib/address.js';

const $ = (id) => document.getElementById(id);

async function save(input) {
  const r = parseRuntimeAddress(input);
  if (!r.ok) { $('msg').textContent = r.reason; return; }
  const { runtime } = await chrome.storage.local.get('runtime');
  if ((runtime || DEFAULT_RUNTIME) === r.origin) { $('msg').textContent = 'No change.'; return; }
  // The default address is in the manifest; another loopback port needs the person's grant.
  if (r.origin !== DEFAULT_RUNTIME && !(await chrome.permissions.request({ origins: [`${r.origin}/*`] }))) {
    $('msg').textContent = 'Chrome did not allow that address. Nothing changed.';
    return;
  }
  await chrome.storage.local.set({ runtime: r.origin });
  await chrome.storage.local.remove('token');
  $('runtime').value = r.origin;
  $('msg').textContent = `Saved. Sai is now expected at ${r.origin}. Pair again from the popup.`;
}

$('form').addEventListener('submit', (e) => { e.preventDefault(); save($('runtime').value); });
$('reset').addEventListener('click', () => save(DEFAULT_RUNTIME));
chrome.storage.local.get('runtime').then(({ runtime }) => { $('runtime').value = runtime || DEFAULT_RUNTIME; });
