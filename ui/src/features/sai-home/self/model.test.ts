import { expect, it } from 'vitest'
import en from '../../../locales/en/saiSelf.json'
import zh from '../../../locales/zh-TW/saiSelf.json'
import { itemBadge, narrativeParts, targetForOrbitItem } from './model'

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
})
