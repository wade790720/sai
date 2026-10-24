import { expect, it } from 'vitest'
import en from '../../../locales/en/saiShell.json'
import zh from '../../../locales/zh-TW/saiShell.json'
import { cardSections } from './partCard'
import type { PartId } from './useHomeLive'

const PARTS: PartId[] = ['knowledge', 'sources', 'memory', 'experience', 'projects', 'skills']
const at = (o: unknown, key: string) => key.split('.').reduce<unknown>((v, k) => (v as Record<string, unknown> | undefined)?.[k], o)

it('gives every part What it is and Why Sai needs it, and How it works only where a real rule exists', () => {
  for (const p of PARTS) expect(cardSections(p).slice(0, 2).map((s) => s.label)).toEqual(['card.what', 'card.why'])
  expect(PARTS.filter((p) => cardSections(p).some((s) => s.how))).toEqual(['memory', 'experience', 'projects', 'skills'])
})

it('has the text of every section in en and zh-TW', () => {
  for (const p of PARTS) for (const s of cardSections(p)) for (const loc of [en, zh]) {
    expect(typeof at(loc, s.label)).toBe('string')
    expect(typeof at(loc, s.text)).toBe('string')
  }
  for (const loc of [en, zh]) expect(typeof at(loc, 'card.inside')).toBe('string')
})
