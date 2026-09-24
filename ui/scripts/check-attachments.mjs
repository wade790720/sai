// Attachment composer state (RUNTIME-CHAT-003D).
//   npm run check:attachments
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { createRequire } from 'node:module'
import ts from 'typescript'

const out = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-attachments-'))
const src = path.resolve(import.meta.dirname, '../src/features/home/attachments/model.ts')
fs.writeFileSync(path.join(out, 'model.js'), ts.transpileModule(fs.readFileSync(src, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText)
const m = createRequire(import.meta.url)(path.join(out, 'model.js'))
const MB = m.MB
const f = (name, size, type = '') => ({ name, size, type })

// 1 / 5 / 4: supported types, per-type and combined limits, the fifth file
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
assert.equal(m.admit(total.slice(0, 2).concat([{ ...total[2] }]), [f('d.txt', 1)])[0].status, 'uploading') // rejected chips do not count

// 6 / 7: header and names — never a path, CJK and Unicode kept
assert.equal(m.filenameHeader('C:\\Users\\me\\報告 v2.pdf'), encodeURIComponent('報告 v2.pdf'))
assert.equal(m.displayName('../../etc/passwd'), 'passwd')
assert.equal(m.displayName('a\u0000b\u0007.txt'), 'ab.txt')
assert.equal(m.displayName('....'), 'attachment')
assert.equal(m.displayName('x'.repeat(300)).length, 120)
assert.equal(m.familyOf('photo', 'image/jpeg'), 'image') // no extension: the mime decides

// 8 / 9 / 10: independent states, retry only the failed one, removal
chips = m.admit([], [f('a.txt', 10), f('b.pdf', 10), f('c.png', 10)])
const [a, b, c] = chips.map((x) => x.key)
const receipt = (id, extra = {}) => ({ attachment_id: id, display_name: id, kind: 'txt', mime: 't', size: 10, state: 'UPLOADED', ...extra })
chips = m.reduce(chips, { type: 'uploaded', key: a, receipt: receipt('att_a') })
chips = m.reduce(chips, { type: 'failed', key: b, error: 'network', retryable: true })
chips = m.reduce(chips, { type: 'failed', key: c, error: 'attachment_type_mismatch', retryable: false })
assert.deepEqual(chips.map((x) => x.status), ['uploaded', 'failed', 'failed'])
assert.deepEqual(m.reduce(chips, { type: 'retry', key: c }).map((x) => x.status), ['uploaded', 'failed', 'failed']) // not retryable
chips = m.reduce(chips, { type: 'retry', key: b })
assert.deepEqual(chips.map((x) => x.status), ['uploaded', 'uploading', 'failed']) // only b, a untouched
assert.deepEqual(m.sendState(chips), { ids: ['att_a'], busy: true }) // 13: an upload in flight blocks send
chips = m.reduce(chips, { type: 'uploaded', key: b, receipt: receipt('att_b') })
assert.deepEqual(m.sendState(chips), { ids: ['att_a', 'att_b'], busy: false })
chips = m.reduce(m.reduce(chips, { type: 'removing', key: a }), { type: 'removed', key: a })
assert.deepEqual(m.sendState(chips).ids, ['att_b'])
// sent: uploads leave the composer, a failed chip stays for the person
assert.deepEqual(m.reduce(chips, { type: 'sent' }).map((x) => x.status), ['failed'])
// re-attaching the same id twice is idempotent
const restored = { key: 'k', name: 'r', size: 1, family: 'text', status: 'uploaded', receipt: receipt('att_r') }
assert.equal(m.reduce(m.reduce([], { type: 'restored', chip: restored }), { type: 'restored', chip: restored }).length, 1)

// 18 / 20 / 21 / 22: routes an image could go to, from the runtime's receipt
const route = (p, host) => ({ provider: p, model: 'm', egress_host: host })
const img = (key, extra) => ({ key, name: key, size: 1, family: 'image', status: 'uploaded', receipt: receipt(key, extra) })
const imgs = [img('i1', { vision_egress: route('qwen', 'dash'), vision_fallbacks: [] }),
  img('i2', { vision_egress: route('qwen', 'dash'), vision_fallbacks: [route('groq', 'groq')] }),
  img('i3', { vision_egress: null, vision_fallbacks: [] })]
assert.deepEqual(m.imageRoutes(imgs).map(m.routeKey), ['qwen|m|dash', 'groq|m|groq'])
assert.equal(m.imagesWithoutRoute(imgs), 1)
assert.notEqual(m.routeKey(route('qwen', 'dash')), m.routeKey(route('qwen', 'evil'))) // a host change is a new route

// 27: a failed send is definite only on a 4xx answer
assert.equal(m.classifySendFailure({ status: 410 }), 'definite')
assert.equal(m.classifySendFailure({ status: 502 }), 'ambiguous')
assert.equal(m.classifySendFailure(new TypeError('Failed to fetch')), 'ambiguous')
assert.equal(m.uploadRetryable({ status: 415 }), false)
assert.equal(m.uploadRetryable({ status: 429 }), true)
assert.equal(m.uploadRetryable(new TypeError('Failed to fetch')), true)

// RUNTIME-DURABILITY-001: a retry of the same send keeps its client_turn_id;
// any change the person made is a new send with a new id.
const base = { text: 'hi', threadId: 't1', attachmentIds: ['a', 'b'], consent: undefined }
const s1 = m.pendingSend(null, base)
assert.match(s1.key, /^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$/)
assert.equal(m.pendingSend(s1, { ...base, attachmentIds: ['b', 'a'] }).key, s1.key) // order is not a change
for (const change of [{ text: 'hi!' }, { threadId: 't2' }, { attachmentIds: ['a'] }, { consent: [route('qwen', 'dash')] }]) {
  assert.notEqual(m.pendingSend(s1, { ...base, ...change }).key, s1.key)
}
assert.notEqual(m.pendingSend(null, base).key, s1.key) // after success the slot is cleared: a new send

console.log('attachment composer checks passed')
