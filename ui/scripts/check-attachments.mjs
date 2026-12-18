import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-attachments-'))
const src = path.resolve(import.meta.dirname, '../src/features/home/attachments/model.ts')
const js = ts.transpileModule(fs.readFileSync(src, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText
// model.js runs alone from a temp folder, so engineName (which loads i18n) becomes a plain join; display names are model.test.ts's job.
const engineStub = "({ engineName: (p, m) => [p, m].filter(Boolean).join(' · ') })"
fs.writeFileSync(path.join(out, 'model.js'), js.replace('require("../../../lib/engineName")', engineStub))
const m = createRequire(import.meta.url)(path.join(out, 'model.js'))
const MB = m.MB
const f = (name, size, type = '') => ({ name, size, type })

let chips = m.admit([], [f('a.txt', 10), f('b.md', 10), f('c.pdf', 10 * MB), f('d.PNG', 9 * MB)])
assert.deepEqual(chips.map((c) => [c.family, c.status]), [['text', 'uploading'], ['text', 'uploading'], ['pdf', 'uploading'], ['image', 'uploading']])
assert.equal(m.admit(chips, [f('e.txt', 1)])[0].error, 'too_many')
assert.equal(m.admit([], [f('big.png', 11 * MB)])[0].error, 'too_large_image')
assert.equal(m.admit([], [f('big.pdf', 21 * MB)])[0].error, 'too_large_pdf')
assert.equal(m.admit([], [f('big.md', 3 * MB)])[0].error, 'too_large_text')
assert.equal(m.admit([], [f('x.docx', 10)])[0].error, 'type_unsupported')
assert.equal(m.admit([], [f('x.svg', 10, 'image/svg+xml')])[0].error, 'type_unsupported')
assert.equal(m.admit([], [f('e.txt', 0)])[0].error, 'empty')
const total = m.admit([], [f('a.pdf', 19 * MB), f('b.pdf', 19 * MB), f('c.png', 5 * MB)])
assert.deepEqual(total.map((c) => c.error ?? c.status), ['uploading', 'uploading', 'total_too_large'])
assert.equal(m.admit(total.slice(0, 2).concat([{ ...total[2] }]), [f('d.txt', 1)])[0].status, 'uploading')

assert.equal(m.filenameHeader('C:\\Users\\me\\報告 v2.pdf'), encodeURIComponent('報告 v2.pdf'))
assert.equal(m.displayName('../../etc/passwd'), 'passwd')
assert.equal(m.displayName('a\u0000b\u0007.txt'), 'ab.txt')
assert.equal(m.displayName('....'), 'attachment')
assert.equal(m.displayName('x'.repeat(300)).length, 120)
assert.equal(m.familyOf('photo', 'image/jpeg'), 'image')

chips = m.admit([], [f('a.txt', 10), f('b.pdf', 10), f('c.png', 10)])
const [a, b, c] = chips.map((x) => x.key)
const receipt = (id, extra = {}) => ({ attachment_id: id, display_name: id, kind: 'txt', mime: 't', size: 10, state: 'UPLOADED', ...extra })
chips = m.reduce(chips, { type: 'uploaded', key: a, receipt: receipt('att_a') })
chips = m.reduce(chips, { type: 'failed', key: b, error: 'network', retryable: true })
chips = m.reduce(chips, { type: 'failed', key: c, error: 'attachment_type_mismatch', retryable: false })
assert.deepEqual(chips.map((x) => x.status), ['uploaded', 'failed', 'failed'])
assert.deepEqual(m.reduce(chips, { type: 'retry', key: c }).map((x) => x.status), ['uploaded', 'failed', 'failed'])
chips = m.reduce(chips, { type: 'retry', key: b })
assert.deepEqual(chips.map((x) => x.status), ['uploaded', 'uploading', 'failed'])
assert.deepEqual(m.sendState(chips), { ids: ['att_a'], busy: true })
chips = m.reduce(chips, { type: 'uploaded', key: b, receipt: receipt('att_b') })
assert.deepEqual(m.sendState(chips), { ids: ['att_a', 'att_b'], busy: false })
chips = m.reduce(m.reduce(chips, { type: 'removing', key: a }), { type: 'removed', key: a })
assert.deepEqual(m.sendState(chips).ids, ['att_b'])
assert.deepEqual(m.reduce(chips, { type: 'sent' }).map((x) => x.status), ['failed'])
const restored = { key: 'k', name: 'r', size: 1, family: 'text', status: 'uploaded', receipt: receipt('att_r') }
assert.equal(m.reduce(m.reduce([], { type: 'restored', chip: restored }), { type: 'restored', chip: restored }).length, 1)

const route = (p, host) => ({ provider: p, model: 'm', egress_host: host })
const img = (key, extra) => ({ key, name: key, size: 1, family: 'image', status: 'uploaded', receipt: receipt(key, extra) })
const imgs = [img('i1', { vision_egress: route('qwen', 'dash'), vision_fallbacks: [] }),
  img('i2', { vision_egress: route('qwen', 'dash'), vision_fallbacks: [route('groq', 'groq')] }),
  img('i3', { vision_egress: null, vision_fallbacks: [] })]
assert.deepEqual(m.imageRoutes(imgs).map(m.routeKey), ['qwen|m|dash', 'groq|m|groq'])
assert.equal(m.imagesWithoutRoute(imgs), 1)
assert.notEqual(m.routeKey(route('qwen', 'dash')), m.routeKey(route('qwen', 'evil')))

assert.equal(m.classifySendFailure({ status: 410 }), 'definite')
assert.equal(m.classifySendFailure({ status: 502 }), 'ambiguous')
assert.equal(m.classifySendFailure(new TypeError('Failed to fetch')), 'ambiguous')
assert.equal(m.uploadRetryable({ status: 415 }), false)
assert.equal(m.uploadRetryable({ status: 429 }), true)
assert.equal(m.uploadRetryable(new TypeError('Failed to fetch')), true)

const base = { text: 'hi', threadId: 't1', attachmentIds: ['a', 'b'], consent: undefined }
const s1 = m.pendingSend(null, base)
assert.match(s1.key, /^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$/)
assert.equal(m.pendingSend(s1, { ...base, attachmentIds: ['b', 'a'] }).key, s1.key)
for (const change of [{ text: 'hi!' }, { threadId: 't2' }, { attachmentIds: ['a'] }, { consent: [route('qwen', 'dash')] }]) {
  assert.notEqual(m.pendingSend(s1, { ...base, ...change }).key, s1.key)
}
assert.notEqual(m.pendingSend(null, base).key, s1.key)

console.log('attachment composer checks passed')
