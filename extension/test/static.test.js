// Static guards: least-privilege manifest, no remote code, no eval, no unexpected network targets.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const manifest = JSON.parse(readFileSync(join(ROOT, 'manifest.json'), 'utf8'));

function files(dir, out = []) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) { if (e.name !== 'test' && e.name !== 'tools') files(p, out); }
    else if (/\.(js|mjs|html|css|json)$/.test(e.name)) out.push(p);
  }
  return out;
}
const shipped = files(ROOT);

test('manifest permissions are exactly the specified minimum', () => {
  assert.equal(manifest.manifest_version, 3);
  assert.deepEqual([...manifest.permissions].sort(), ['activeTab', 'contextMenus', 'scripting', 'storage']);
  assert.deepEqual([...manifest.host_permissions].sort(), ['http://127.0.0.1:8787/*', 'https://www.youtube.com/watch*']);
  // https://*/* is OPTIONAL: Chrome grants only the one https origin the person types in options.
  assert.deepEqual([...manifest.optional_host_permissions].sort(), ['http://127.0.0.1/*', 'http://localhost/*', 'https://*/*']);
  assert.ok(!manifest.host_permissions.some((h) => h.includes('*/*')), 'no wildcard host is granted at install');
  assert.equal(manifest.optional_permissions, undefined);
  assert.deepEqual(manifest.content_scripts.flatMap((c) => c.matches), ['https://www.youtube.com/watch*']);
  assert.deepEqual(manifest.web_accessible_resources.flatMap((w) => w.matches), ['https://www.youtube.com/*']);
  assert.equal(manifest.externally_connectable, undefined);
  assert.equal(manifest.content_security_policy, undefined, 'keep the MV3 default CSP (no remote code)');
  const raw = JSON.stringify({ ...manifest, optional_host_permissions: [] });
  for (const bad of ['<all_urls>', '*://*/*', 'http://*/*', 'https://*/*', 'webRequest', 'tabs"', 'cookies', 'history']) {
    assert.ok(!raw.includes(bad), `manifest must not contain ${bad}`);
  }
});

test('every file the manifest names exists', () => {
  const named = [manifest.background.service_worker, manifest.action.default_popup, manifest.options_ui.page,
    ...manifest.content_scripts.flatMap((c) => c.js), ...manifest.web_accessible_resources.flatMap((w) => w.resources),
    ...Object.values(manifest.icons)];
  for (const f of named) assert.ok(existsSync(join(ROOT, f)), f);
});

test('no eval, new Function, string timers or remote script loading', () => {
  for (const f of shipped) {
    const src = readFileSync(f, 'utf8');
    const name = relative(ROOT, f);
    assert.ok(!/\beval\s*\(/.test(src), `${name}: eval`);
    assert.ok(!/new\s+Function\b/.test(src), `${name}: new Function`);
    assert.ok(!/set(Timeout|Interval)\s*\(\s*['"`]/.test(src), `${name}: string timer`);
    assert.ok(!/importScripts\s*\(/.test(src), `${name}: importScripts`);
    assert.ok(!/<script[^>]+src=["']https?:/i.test(src), `${name}: remote <script>`);
    assert.ok(!/@import\s+url\(\s*['"]?https?:/i.test(src), `${name}: remote CSS`);
    assert.ok(!/\.innerHTML\s*=|insertAdjacentHTML|document\.write/.test(src), `${name}: HTML injection sink`);
    assert.ok(!/console\.(log|info|debug)\([^)]*token/i.test(src), `${name}: logs a token`);
  }
});

test('only loopback and youtube.com URLs appear in shipped code', () => {
  const allowed = /^(http:\/\/127\.0\.0\.1(:8787)?\/?|http:\/\/localhost\/?|https:\/\/www\.youtube\.com(\/|$))/;
  for (const f of shipped) {
    if (f.endsWith('manifest.json')) continue;
    for (const url of readFileSync(f, 'utf8').match(/https?:\/\/[^\s'"`)<>]+/g) || []) {
      assert.ok(allowed.test(url), `${relative(ROOT, f)}: unexpected URL ${url}`);
    }
  }
});

test('fetch is only called in the API module and the YouTube script', () => {
  for (const f of shipped) {
    const name = relative(ROOT, f).replace(/\\/g, '/');
    if (/\bfetch\s*\(/.test(readFileSync(f, 'utf8'))) assert.ok(['youtube.js'].includes(name), `${name} calls fetch directly`);
  }
});

test('the service worker keeps storage away from content scripts', () => {
  assert.match(readFileSync(join(ROOT, 'background.js'), 'utf8'), /setAccessLevel\?\.\(\{ accessLevel: 'TRUSTED_CONTEXTS' \}\)/);
});

test('token-bearing calls go through the server proof (callVerified), never straight to callRuntime', () => {
  for (const name of ['background.js', 'popup.js']) {
    const src = readFileSync(join(ROOT, name), 'utf8');
    for (const m of src.matchAll(/callRuntime\(\{[^}]*\}/g)) assert.ok(!/token/.test(m[0]), `${name}: ${m[0]}`);
  }
});
