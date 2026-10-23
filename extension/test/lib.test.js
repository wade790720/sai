import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildTextQuoteSelector, pageUrl } from '../lib/selector.js';
import { videoIdFromUrl, extractPlayerResponse, pickCaptionTrack, json3Url, parseJson3, currentLineIndex, fmtTime, transcriptProblem } from '../lib/captions.js';
import { parseRuntimeAddress, DEFAULT_RUNTIME } from '../lib/address.js';
import { callRuntime, highlightProblem } from '../lib/api.js';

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
  assert.match(transcriptProblem({ ...ok, video_id: 'x' }), /video id/);
  assert.match(transcriptProblem({ ...ok, lines: [] }), /no transcript/);
  assert.match(transcriptProblem({ ...ok, lines: Array.from({ length: 4001 }, (_, i) => ({ t: i, text: 'a' })) }), /4001/);
  assert.match(transcriptProblem({ ...ok, lines: Array.from({ length: 1000 }, (_, i) => ({ t: i, text: 'a'.repeat(500) })) }), /400 KB/);
});

test('runtime address: loopback http with explicit port only', () => {
  assert.deepEqual(parseRuntimeAddress('http://127.0.0.1:8787'), { ok: true, origin: DEFAULT_RUNTIME });
  assert.deepEqual(parseRuntimeAddress(' http://localhost:9911/ '), { ok: true, origin: 'http://localhost:9911' });
  for (const bad of ['https://127.0.0.1:8787', 'http://example.com:8787', 'http://127.0.0.1', 'http://127.0.0.1:8787/v1',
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
  assert.match((await run(() => { throw new TypeError('x'); })).message, /isn't running/);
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
