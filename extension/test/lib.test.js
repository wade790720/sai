import './chrome-i18n-stub.js'; // messages come from _locales/zh_TW, as in a zh-TW Chrome
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildTextQuoteSelector, pageUrl } from '../lib/selector.js';
import { videoIdFromUrl, extractPlayerResponse, pickCaptionTrack, json3Url, parseJson3, currentLineIndex, fmtTime, transcriptProblem } from '../lib/captions.js';
import { parseRuntimeAddress, DEFAULT_RUNTIME } from '../lib/address.js';
import { callRuntime, callVerified, helloProof, highlightProblem, verifyRuntime } from '../lib/api.js';
import { createHash, createHmac } from 'node:crypto';

test('TextQuoteSelector: collapses whitespace and cuts context to 64 chars', () => {
  const r = buildTextQuoteSelector('  the  quick\n brown ', 'x'.repeat(100) + ' before\n', ' after ' + 'y'.repeat(100));
  assert.equal(r.ok, true);
  assert.equal(r.exact, 'the quick brown');
  assert.ok(r.prefix.length <= 64 && r.prefix.endsWith('before'));
  assert.ok(r.suffix.length <= 64 && r.suffix.startsWith('after'));
});

test('TextQuoteSelector: refuses empty and > 500 chars', () => {
  assert.equal(buildTextQuoteSelector('   ').ok, false);
  const long = buildTextQuoteSelector('a'.repeat(501));
  assert.equal(long.ok, false);
  assert.match(long.reason, /501/);
  assert.equal(buildTextQuoteSelector('a'.repeat(500)).ok, true);
});

test('pageUrl drops the fragment and refuses non-http', () => {
  assert.equal(pageUrl('https://ex.com/a?b=1#frag'), 'https://ex.com/a?b=1');
  assert.equal(pageUrl('chrome://settings'), null);
  assert.equal(pageUrl('not a url'), null);
});

test('videoIdFromUrl', () => {
  assert.equal(videoIdFromUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3'), 'dQw4w9WgXcQ');
  assert.equal(videoIdFromUrl('https://www.youtube.com/shorts/dQw4w9WgXcQ'), null);
  assert.equal(videoIdFromUrl('https://evil.com/watch?v=dQw4w9WgXcQ'), null);
  assert.equal(videoIdFromUrl('https://www.youtube.com/watch?v=bad'), null);
});

test('extractPlayerResponse handles braces inside strings', () => {
  const html = '<script>var ytInitialPlayerResponse = {"a":"x}{\\"y","captions":{"n":1}};var other={};</script>';
  assert.deepEqual(extractPlayerResponse(html), { a: 'x}{"y', captions: { n: 1 } });
  assert.equal(extractPlayerResponse('<html></html>'), null);
});

test('pickCaptionTrack prefers a human track in the person language', () => {
  const tracks = [
    { languageCode: 'en', kind: 'asr', baseUrl: 'a' },
    { languageCode: 'de', baseUrl: 'b' },
    { languageCode: 'en', baseUrl: 'c' },
  ];
  assert.equal(pickCaptionTrack(tracks, 'en-US').baseUrl, 'c');
  assert.equal(pickCaptionTrack(tracks, 'fr').baseUrl, 'b');
  assert.equal(pickCaptionTrack([{ languageCode: 'en', kind: 'asr', baseUrl: 'a' }], 'fr').baseUrl, 'a');
  assert.equal(pickCaptionTrack([], 'en'), null);
  assert.equal(pickCaptionTrack(undefined), null);
});

test('json3Url stays on youtube.com', () => {
  assert.equal(json3Url('/api/timedtext?v=x&lang=en'), 'https://www.youtube.com/api/timedtext?v=x&lang=en&fmt=json3');
  assert.match(json3Url('https://www.youtube.com/api/timedtext?fmt=srv3'), /fmt=json3$/);
  assert.equal(json3Url('https://evil.com/api/timedtext'), null);
});

test('parseJson3 joins segments, drops blanks, sorts, seconds', () => {
  const lines = parseJson3({
    events: [
      { tStartMs: 0, dDurationMs: 100 },
      { tStartMs: 4200, segs: [{ utf8: 'second' }, { utf8: '\nline' }] },
      { tStartMs: 1500, segs: [{ utf8: 'first ' }, { utf8: ' line' }] },
      { tStartMs: 5000, segs: [{ utf8: '\n' }] },
    ],
  });
  assert.deepEqual(lines, [{ t: 1.5, text: 'first line' }, { t: 4.2, text: 'second line' }]);
  assert.deepEqual(parseJson3({}), []);
  assert.deepEqual(parseJson3(null), []);
});

test('currentLineIndex', () => {
  const lines = [{ t: 1 }, { t: 3 }, { t: 7 }];
  assert.equal(currentLineIndex(lines, 0), 0);
  assert.equal(currentLineIndex(lines, 1), 0);
  assert.equal(currentLineIndex(lines, 2.9), 0);
  assert.equal(currentLineIndex(lines, 3), 1);
  assert.equal(currentLineIndex(lines, 100), 2);
  assert.equal(currentLineIndex([], 5), -1);
});

test('fmtTime', () => {
  assert.equal(fmtTime(0), '0:00');
  assert.equal(fmtTime(75.9), '1:15');
  assert.equal(fmtTime(3725), '1:02:05');
});

test('transcriptProblem enforces Sai bounds', () => {
  const ok = { video_id: 'dQw4w9WgXcQ', lines: [{ t: 0, text: 'hi' }] };
  assert.equal(transcriptProblem(ok), null);
  assert.match(transcriptProblem({ ...ok, video_id: 'x' }), /影片 ID/);
  assert.match(transcriptProblem({ ...ok, lines: [] }), /沒有可以送出的逐字稿/);
  assert.match(transcriptProblem({ ...ok, lines: Array.from({ length: 4001 }, (_, i) => ({ t: i, text: 'a' })) }), /4001/);
  assert.match(transcriptProblem({ ...ok, lines: Array.from({ length: 1000 }, (_, i) => ({ t: i, text: 'a'.repeat(500) })) }), /400 KB/);
});

test('runtime address: loopback http with explicit port only', () => {
  assert.deepEqual(parseRuntimeAddress('http://127.0.0.1:8787'), { ok: true, origin: DEFAULT_RUNTIME });
  assert.deepEqual(parseRuntimeAddress(' http://localhost:9911/ '), { ok: true, origin: 'http://localhost:9911' });
  // A hosted Sai: https only, any host, port optional, still no path or credentials.
  assert.deepEqual(parseRuntimeAddress('https://sai.example.com/'), { ok: true, origin: 'https://sai.example.com' });
  assert.deepEqual(parseRuntimeAddress('https://127.0.0.1:8787'), { ok: true, origin: 'https://127.0.0.1:8787' });
  for (const bad of ['https://sai.example.com/app', 'https://u:p@sai.example.com', 'https://sai.example.com/?x=1',
    'http://example.com:8787', 'http://127.0.0.1', 'http://127.0.0.1:8787/v1',
    'http://user:pw@127.0.0.1:8787', 'http://127.0.0.2:8787', 'http://127.0.0.1.evil.com:8787', 'http://[::1]:8787', '', null, 'file:///x']) {
    assert.equal(parseRuntimeAddress(bad).ok, false, String(bad));
  }
});

const fakeFetch = (impl) => async (url, init) => impl(url, init);
const jsonRes = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

test('callRuntime: sends token header and JSON, returns data', async () => {
  let seen;
  const r = await callRuntime({
    runtime: 'http://127.0.0.1:9', path: '/v1/capture/highlight', method: 'POST', token: 'T', body: { a: 1 },
    fetchImpl: fakeFetch((url, init) => { seen = { url, init }; return jsonRes(201, { id: 'exc_1' }); }),
  });
  assert.deepEqual(r, { ok: true, status: 201, data: { id: 'exc_1' } });
  assert.equal(seen.url, 'http://127.0.0.1:9/v1/capture/highlight');
  assert.equal(seen.init.headers['X-Sai-Capture-Token'], 'T');
  assert.equal(seen.init.body, '{"a":1}');
  assert.equal(seen.init.credentials, 'omit');
});

test('callRuntime: error mapping', async () => {
  const run = (impl, extra = {}) => callRuntime({ runtime: 'http://127.0.0.1:9', path: '/x', fetchImpl: fakeFetch(impl), ...extra });
  // Only Sai's own token refusals mean "pair again"; another 401/403 keeps the token.
  assert.equal((await run(() => jsonRes(401, { error: 'capture_unauthorized' }))).code, 'repair');
  assert.equal((await run(() => jsonRes(403, { error: 'forbidden_origin' }))).code, 'repair');
  assert.equal((await run(() => jsonRes(401, {}))).code, 'refused');
  assert.equal((await run(() => jsonRes(403, { error: 'host_not_allowed' }))).code, 'refused');
  assert.equal((await run(() => { throw new TypeError('Failed to fetch'); })).code, 'offline');
  assert.match((await run(() => { throw new TypeError('x'); })).message, /沒有在執行/);
  const refused = await run(() => jsonRes(400, { error: 'quote_too_long' }));
  assert.equal(refused.code, 'refused');
  assert.match(refused.message, /quote_too_long/);
  const noJson = await run(() => ({ ok: false, status: 500, json: async () => { throw new SyntaxError(); } }));
  assert.match(noJson.message, /HTTP 500/);
  const slow = await run((url, init) => new Promise((_, rej) => init.signal.addEventListener('abort', () => rej(Object.assign(new Error('aborted'), { name: 'AbortError' })))), { timeoutMs: 20 });
  assert.equal(slow.code, 'timeout');
});

test('callRuntime: the token never appears in an error message', async () => {
  const r = await callRuntime({ runtime: 'http://127.0.0.1:9', path: '/x', token: 'SECRET-TOKEN', fetchImpl: fakeFetch(() => jsonRes(401, {})) });
  assert.ok(!JSON.stringify(r).includes('SECRET-TOKEN'));
});

test('highlightProblem', () => {
  const video = { kind: 'video', source_ref: 'youtube:dQw4w9WgXcQ', t_start: 12.3 };
  const web = { kind: 'web', url: 'https://ex.com/a', exact: 'q', prefix: '', suffix: '', title: 't' };
  assert.equal(highlightProblem({ quote: 'q', note: '', intent: 'INSIGHT', anchor: video }), null);
  assert.equal(highlightProblem({ quote: 'q', intent: 'APPLY', anchor: web }), null);
  assert.ok(highlightProblem({ quote: '', intent: 'INSIGHT', anchor: video }));
  assert.ok(highlightProblem({ quote: 'a'.repeat(501), intent: 'INSIGHT', anchor: video }));
  assert.ok(highlightProblem({ quote: 'q', intent: 'LIKE', anchor: video }));
  assert.ok(highlightProblem({ quote: 'q', intent: 'INSIGHT', anchor: { ...video, source_ref: 'vimeo:1' } }));
  assert.ok(highlightProblem({ quote: 'q', intent: 'INSIGHT', anchor: { ...web, url: 'javascript:alert(1)' } }));
  assert.ok(highlightProblem({ quote: 'q', intent: 'INSIGHT', anchor: { kind: 'chat' } }));
  assert.ok(highlightProblem({ quote: 'q', note: 'n'.repeat(2001), intent: 'INSIGHT', anchor: video }));
});

// A fake runtime: /v1/capture/hello answers with HMAC(sha256(pairedToken), challenge); other paths call `onCall`.
function fakeRuntime({ pairedToken, onCall = () => jsonRes(200, { ok: true }) }) {
  const calls = [];
  const impl = (url, init) => {
    const u = new URL(url);
    calls.push({ path: u.pathname, token: init.headers['X-Sai-Capture-Token'] });
    if (u.pathname === '/v1/capture/hello') {
      if (!pairedToken) return jsonRes(401, { ok: false, error: 'not_paired' });
      const key = createHash('sha256').update(pairedToken).digest();
      return jsonRes(200, { ok: true, proof: createHmac('sha256', key).update(u.searchParams.get('challenge')).digest('hex') });
    }
    return onCall(u, init);
  };
  return { calls, fetchImpl: fakeFetch(impl) };
}
const RT = 'http://127.0.0.1:9';

test('helloProof matches the server formula', async () => {
  const want = createHmac('sha256', createHash('sha256').update('tok').digest()).update('ab'.repeat(16)).digest('hex');
  assert.equal(await helloProof('tok', 'ab'.repeat(16)), want);
});

test('verifyRuntime: sends a fresh random challenge and no token', async () => {
  const rt = fakeRuntime({ pairedToken: 'T' });
  assert.deepEqual(await verifyRuntime({ runtime: RT, token: 'T', fetchImpl: rt.fetchImpl }), { ok: true });
  assert.equal(rt.calls[0].token, undefined);
  const seen = [];
  const spy = fakeFetch((url) => { seen.push(new URL(url).searchParams.get('challenge')); return jsonRes(401, {}); });
  await verifyRuntime({ runtime: RT, token: 'T', fetchImpl: spy });
  await verifyRuntime({ runtime: RT, token: 'T', fetchImpl: spy });
  assert.match(seen[0], /^[0-9a-f]{64}$/);
  assert.notEqual(seen[0], seen[1]);
});

// CAPTURE-HELLO-ORIGIN-001: Chrome background GET omits Origin; a runtime that
// still answers with the pairing HMAC must verify. A runtime that 403s without
// Origin leaves the popup on Not verified (the pre-fix defect).
test('verifyRuntime: Chrome background hello without Origin', async () => {
  const calls = [];
  const pairedToken = 'T';
  const fixed = fakeFetch((url, init) => {
    const u = new URL(url);
    const origin = init.headers?.Origin ?? init.headers?.origin;
    calls.push({ path: u.pathname, origin, token: init.headers?.['X-Sai-Capture-Token'] });
    assert.equal(u.pathname, '/v1/capture/hello');
    if (origin) return jsonRes(403, { ok: false, error: 'forbidden_origin' });
    const key = createHash('sha256').update(pairedToken).digest();
    return jsonRes(200, { ok: true, proof: createHmac('sha256', key).update(u.searchParams.get('challenge')).digest('hex') });
  });
  assert.deepEqual(await verifyRuntime({ runtime: RT, token: pairedToken, fetchImpl: fixed }), { ok: true });
  assert.equal(calls[0].origin, undefined);
  assert.equal(calls[0].token, undefined);

  const broken = fakeFetch(() => jsonRes(403, { ok: false, error: 'forbidden_origin' }));
  assert.equal((await verifyRuntime({ runtime: RT, token: pairedToken, fetchImpl: broken })).code, 'unverified');
});

test('callVerified: a squatter never receives the token and never causes a repair', async () => {
  // replays a proof it recorded earlier, then refuses like Sai would
  const squatter = fakeRuntime({ pairedToken: 'OTHER', onCall: () => jsonRes(401, { error: 'capture_unauthorized' }) });
  const r = await callVerified({ verified: new Set(), runtime: RT, token: 'T', path: '/v1/capture/highlight', method: 'POST', body: {}, fetchImpl: squatter.fetchImpl });
  assert.equal(r.code, 'unverified');
  assert.ok(squatter.calls.every((c) => c.token === undefined && c.path === '/v1/capture/hello'));
  const unpaired = fakeRuntime({});
  assert.equal((await callVerified({ verified: new Set(), runtime: RT, token: 'T', path: '/x', fetchImpl: unpaired.fetchImpl })).code, 'unverified');
  const garbage = fakeFetch(() => jsonRes(200, { ok: true, proof: 'nope' }));
  assert.equal((await callVerified({ verified: new Set(), runtime: RT, token: 'T', path: '/x', fetchImpl: garbage })).code, 'unverified');
});

test('callVerified: the paired runtime gets the token once proven; proof is cached', async () => {
  const rt = fakeRuntime({ pairedToken: 'T', onCall: () => jsonRes(201, { id: 'exc_1' }) });
  const verified = new Set();
  const call = () => callVerified({ verified, runtime: RT, token: 'T', path: '/v1/capture/highlight', method: 'POST', body: {}, fetchImpl: rt.fetchImpl });
  assert.equal((await call()).ok, true);
  assert.equal((await call()).ok, true);
  assert.deepEqual(rt.calls.map((c) => c.path), ['/v1/capture/hello', '/v1/capture/highlight', '/v1/capture/highlight']);
  assert.equal(rt.calls[1].token, 'T');
});

test('callVerified: repair only when the runtime still proves the pairing after the refusal', async () => {
  let swapped = false;
  // proves, then a squatter takes the port: the refusal must not become a repair
  const impl = fakeRuntime({ pairedToken: 'T', onCall: () => { swapped = true; return jsonRes(401, { error: 'capture_unauthorized' }); } });
  const mixed = fakeFetch((url, init) => (swapped && new URL(url).pathname === '/v1/capture/hello' ? jsonRes(401, { error: 'not_paired' }) : impl.fetchImpl(url, init)));
  const verified = new Set();
  assert.equal((await callVerified({ verified, runtime: RT, token: 'T', path: '/x', fetchImpl: mixed })).code, 'unverified');
  assert.equal(verified.size, 0);
  const still = fakeRuntime({ pairedToken: 'T', onCall: () => jsonRes(403, { error: 'forbidden_origin' }) });
  assert.equal((await callVerified({ verified: new Set(), runtime: RT, token: 'T', path: '/x', fetchImpl: still.fetchImpl })).code, 'repair');
  const offline = fakeFetch(() => { throw new TypeError('Failed to fetch'); });
  assert.equal((await callVerified({ verified: new Set(), runtime: RT, token: 'T', path: '/x', fetchImpl: offline })).code, 'offline');
});
