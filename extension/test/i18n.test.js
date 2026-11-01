// UIUX-FIX-EXT-001: every person-facing string comes from _locales, and the pairing steps name
// the labels Sai really shows (ui/src/locales/*), so a person can follow them.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadMessages, getMessageFrom } from './chrome-i18n-stub.js';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const UI_LOCALES = join(ROOT, '..', 'ui', 'src', 'locales');
const zh = loadMessages('zh_TW');
const en = loadMessages('en');
const read = (f) => readFileSync(join(ROOT, f), 'utf8');
const subsIn = (m) => [...m.matchAll(/\$([1-9])/g)].map((x) => x[1]).sort().join();

test('manifest uses _locales with zh_TW as the default', () => {
  const manifest = JSON.parse(read('manifest.json'));
  assert.equal(manifest.default_locale, 'zh_TW');
  for (const v of [manifest.name, manifest.description]) {
    const key = v.match(/^__MSG_(\w+)__$/)?.[1];
    assert.ok(key && zh[key] && en[key], v);
  }
  assert.ok(manifest.web_accessible_resources[0].resources.includes('lib/i18n.js'), 'captions/selector import i18n.js inside YouTube');
});

test('zh_TW and en have the same keys and the same substitutions', () => {
  assert.deepEqual(Object.keys(en).sort(), Object.keys(zh).sort());
  for (const k of Object.keys(zh)) assert.equal(subsIn(en[k].message), subsIn(zh[k].message), k);
});

test('every key the code uses exists', () => {
  const files = ['popup.html', 'options.html', 'popup.js', 'options.js', 'background.js', 'sticky.js', 'youtube.js',
    ...readdirSync(join(ROOT, 'lib')).map((f) => `lib/${f}`)];
  const used = new Set(['htmlLang']);
  for (const f of files) {
    const src = read(f).split('\n').filter((l) => !/^\s*\/\//.test(l)).join('\n');
    for (const m of src.matchAll(/\bt\(\s*'(\w+)'/g)) used.add(m[1]);
    for (const m of src.matchAll(/data-i18n(?:-placeholder)?="(\w+)"/g)) used.add(m[1]);
    for (const m of src.matchAll(/\bt\(`(\w+)_\$\{/g)) for (const k of Object.keys(zh)) if (k.startsWith(`${m[1]}_`)) used.add(k);
  }
  for (const k of used) assert.ok(zh[k], `missing key ${k}`);
  assert.ok(used.size > 80, `only ${used.size} keys found; the scan is broken`);
});

test('no English sentence is left in the shipped UI code', () => {
  for (const f of ['popup.html', 'options.html']) {
    const text = read(f).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
    assert.ok(!/[A-Za-z]{3,} [a-z]{2,}/.test(text), `${f}: ${text}`);
  }
  for (const f of ['popup.js', 'options.js', 'background.js', 'sticky.js', 'youtube.js', 'lib/api.js', 'lib/address.js', 'lib/selector.js', 'lib/captions.js']) {
    const code = read(f).split('\n').filter((l) => !/^\s*(\/\/|\/\*|\*)/.test(l)).join('\n');
    // A quoted string that reads like a sentence: a capital letter, then words with spaces.
    const hit = code.match(/(['"`])[A-Z][a-z]+(?: [a-z']+){2,}[^'"`]*\1/);
    assert.equal(hit, null, `${f}: ${hit?.[0]}`);
  }
});

test('the pairing steps name the labels Sai shows (zh-TW and en)', () => {
  for (const [msgs, dir] of [[zh, 'zh-TW'], [en, 'en']]) {
    const setup = JSON.parse(readFileSync(join(UI_LOCALES, dir, 'saiSetup.json'), 'utf8'));
    const shell = JSON.parse(readFileSync(join(UI_LOCALES, dir, 'saiShell.json'), 'utf8'));
    const settings = setup.settings.title;
    assert.ok(JSON.stringify(shell).includes(`"${settings}"`), `${dir}: the Sai shell also calls it "${settings}"`);
    const step1 = msgs.popup_step1.message;
    for (const label of [settings, setup.extension.title, setup.extension.connect]) {
      assert.ok(step1.includes(label), `${dir}: step 1 must name "${label}": ${step1}`);
    }
    assert.equal(msgs.popup_connect.message, setup.extension.connect, `${dir}: the popup button matches Sai`);
    assert.ok(msgs.popup_codeWrong.message.includes(setup.extension.newCode), `${dir}: wrong-code help names "${setup.extension.newCode}"`);
    assert.ok(msgs.popup_disconnected.message.includes(setup.extension.disconnect), `${dir}: names "${setup.extension.disconnect}"`);
  }
});

test('highlight card intents use the Sai highlight names', () => {
  const hl = JSON.parse(readFileSync(join(UI_LOCALES, 'zh-TW', 'saiHighlight.json'), 'utf8'));
  for (const i of ['INSIGHT', 'DISAGREE', 'QUESTION', 'APPLY']) assert.equal(zh[`intent_${i}`].message, hl.intent[i]);
  assert.equal(zh.sticky_save.message, hl.editor.save);
  assert.equal(zh.sticky_intentLabel.message, hl.editor.intent);
});

test('substitutions work the way Chrome fills them', () => {
  const get = getMessageFrom(zh);
  assert.equal(get('popup_connectedTo', ['我的 Sai']), '已連線到 我的 Sai。');
  assert.match(get('sel_tooLong', ['501', '500']), /501.*500/);
});

test('extension colors are Sai Home values, not a fourth palette', () => {
  const home = readFileSync(join(ROOT, '..', 'ui', 'src', 'features', 'sai-home', 'shell', 'sai-home-next.css'), 'utf8');
  const hl = readFileSync(join(ROOT, '..', 'ui', 'src', 'features', 'sai-home', 'highlight', 'highlight.css'), 'utf8');
  const tok = (src, name) => src.match(new RegExp(`--${name}:\\s*([^;]+);`))?.[1].trim();
  const css = read('ui.css');
  for (const [mine, theirs] of [['bg', 'sn-bg'], ['ink', 'sn-ink'], ['ink-2', 'sn-ink-2'], ['line', 'sn-line'], ['hl', 'sn-hl']]) {
    assert.equal(tok(css, mine), tok(home, theirs), `ui.css --${mine}`);
  }
  for (const f of ['sticky.js', 'youtube.js']) {
    const src = read(f);
    for (const i of ['insight', 'disagree', 'question', 'apply']) assert.equal(tok(src, `i-${i}`), tok(hl, `i-${i}`), `${f} --i-${i}`);
    assert.ok(!/system-ui, -apple-system/.test(src), `${f}: uses the Sai font stack`);
  }
  assert.match(css, /--font:\s*"Inter"/);
});
