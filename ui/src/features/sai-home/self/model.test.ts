import { expect, it } from 'vitest'
import en from '../../../locales/en/saiSelf.json'
import zh from '../../../locales/zh-TW/saiSelf.json'
import { evidenceOf, itemBadge, localDate, narrativeParts, styleReference, styleYouDisplay, targetForOrbitItem } from './model'

const keys = (o: object, at = ''): string[] =>
  Object.entries(o).flatMap(([k, v]) => (v && typeof v === 'object' ? keys(v, `${at}${k}.`) : [`${at}${k}`])).sort()

it('saiSelf has the same keys in en and zh-TW', () => {
  expect(keys(zh)).toEqual(keys(en))
})

it('maps orbit memory items to a document target', () => {
  expect(targetForOrbitItem('m-PROFILE')).toEqual({ category: 'PROFILE' })
  expect(targetForOrbitItem('memory-guesses')).toEqual({ guesses: true })
  expect(targetForOrbitItem('projects-guesses')).toBeNull()
  expect(targetForOrbitItem('k-CONCEPT')).toBeNull()
  for (const id of ['k-highlights', 'src-chats', 'exp-runs', 'p-ctx_0123456789ab', 'projects-archived', 'sk-on']) expect(targetForOrbitItem(id)).toBeNull()
})

it('turns cite markers into item numbers', () => {
  const items = [{ id: 'ctx_aaaaaaaaaaaa' }, { id: 'ctx_bbbbbbbbbbbb' }]
  expect(narrativeParts('你需要時間。[ctx_bbbbbbbbbbbb][ctx_cccccccccccc] 你早起。[ctx_aaaaaaaaaaaa]', items)).toEqual([
    { text: '你需要時間。' },
    { cite: 2, id: 'ctx_bbbbbbbbbbbb' },
    { cite: 0, id: 'ctx_cccccccccccc' },
    { text: ' 你早起。' },
    { cite: 1, id: 'ctx_aaaaaaaaaaaa' },
  ])
  expect(narrativeParts('我自己寫的。', items)).toEqual([{ text: '我自己寫的。' }])
})

it('badges say whose words an item is', () => {
  expect(itemBadge({ origin: 'DECLARED', lifecycle: 'CONFIRMED' })).toBe('said')
  expect(itemBadge({ origin: 'INFERRED', lifecycle: 'CONFIRMED' })).toBe('confirmed')
  expect(itemBadge({ origin: 'INFERRED', lifecycle: 'CONFIRMED', needs_reconfirmation: true })).toBe('inferred')
  expect(itemBadge({ origin: 'INFERRED', lifecycle: 'CANDIDATE' })).toBe('inferred')
  expect(itemBadge({ origin: 'DECLARED', lifecycle: 'ADMITTED' })).toBe('admitted')
})

it('reads an imported style image from its collection path and leaves a rewritten sentence alone', () => {
  const path = '喜歡的貼文風格/s1.jpg'
  const metadata = { source: 'collection_intake', collection_path: path }
  const content = `風格參考圖（style reference image）：${path}`
  const t = (key: string, opts?: Record<string, unknown>) => {
    if (key === 'item.styleTitleFolder') return `風格參考圖 · ${opts?.folder}`
    if (key === 'item.styleTitle') return '風格參考圖'
    if (key === 'item.styleSource') return `匯入自「${opts?.folder}」資料夾`
    if (key === 'item.styleSourceBare') return '匯入的檔案'
    return key
  }
  expect(styleReference({ content, metadata })).toEqual({ folder: '喜歡的貼文風格', generated: true })
  expect(styleReference({ content: '你改寫的句子', metadata })).toEqual({ folder: '喜歡的貼文風格', generated: false })
  expect(styleReference({ content, metadata: { source: 'collection_intake', collection_path: 'instagram/instagram-2024-05.md' } })).toBeNull()
  expect(styleReference({ content, metadata: { source: 'collection_intake', collection_path: '../secret.png' } })).toBeNull()
  expect(styleReference({ content, metadata: { source: 'manual', collection_path: path } })).toBeNull()
  expect(styleYouDisplay({ content, metadata }, t)).toEqual({
    text: '風格參考圖 · 喜歡的貼文風格',
    tip: '風格參考圖 · 喜歡的貼文風格 · 匯入自「喜歡的貼文風格」資料夾',
  })
  expect(styleYouDisplay({ content: '你改寫的句子', metadata }, t)).toBeNull()
})

it('evidence shows the turn, the daily review, or a turn that is gone', () => {
  const base = { provenance: 'future_inference_proposal', origin: 'INFERRED', thread_title: null, run_count: 1, quote: null, daily_review: false }
  const turn = { state: 'found' as const, thread_id: 'thr_1', message_id: 'msg_1', at: '2026-10-30T23:30:00+00:00', text: '我每天跑步' }
  expect(evidenceOf({ ...base, turn })).toEqual({ kind: 'turn', text: '我每天跑步', date: localDate(turn.at), threadId: 'thr_1', messageId: 'msg_1' })
  expect(localDate(turn.at)).toMatch(/^2026-1[01]-\d\d$/)
  expect(evidenceOf({ ...base, daily_review: true, turn: null })).toEqual({ kind: 'daily' })
  expect(evidenceOf({ ...base, turn: { state: 'missing' } })).toEqual({ kind: 'missing' })
  expect(evidenceOf({ ...base, origin: 'DECLARED', run_count: 0, turn: null })).toBeNull()
  expect(localDate('not a date')).toBe('not a date')
})
