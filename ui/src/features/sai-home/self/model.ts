import type { SelfDocItem } from '../../../lib/runtimeApi'

/** Where the orbit sends the person: one section, or every section's guesses ("推測"). */
export type SelfTarget = { category?: string; guesses?: boolean }

export const sectionId = (category: string) => `self-${category}`

/** The orbit's memory item ids: m-PROFILE … m-LANGUAGE, and memory-guesses. Anything else: null. */
export function targetForOrbitItem(id: string): SelfTarget | null {
  if (id === 'memory-guesses') return { guesses: true }
  return id.startsWith('m-') ? { category: id.slice(2) } : null
}

/** The badge under an item: the person's own words, a confirmed inference, or Sai's inference. */
export function itemBadge(item: Pick<SelfDocItem, 'origin' | 'lifecycle' | 'needs_reconfirmation'>): 'said' | 'confirmed' | 'inferred' {
  if (item.origin !== 'INFERRED') return 'said'
  return item.lifecycle === 'CONFIRMED' && !item.needs_reconfirmation ? 'confirmed' : 'inferred'
}

export type NarrativePart = { text: string } | { cite: number; id: string }

/** A narrative with its [ctx_…] markers turned into numbers: the item's place in `items`, 1-based. An id not listed (archived since) becomes 0. */
export function narrativeParts(text: string, items: { id: string }[]): NarrativePart[] {
  const out: NarrativePart[] = []
  let last = 0
  for (const m of text.matchAll(/\[(ctx_[0-9a-f]+)\]/g)) {
    if (m.index > last) out.push({ text: text.slice(last, m.index) })
    out.push({ cite: items.findIndex((i) => i.id === m[1]) + 1, id: m[1] })
    last = m.index + m[0].length
  }
  if (last < text.length) out.push({ text: text.slice(last) })
  return out
}
