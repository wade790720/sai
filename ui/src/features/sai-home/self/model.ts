import type { SelfDocItem } from '../../../lib/runtimeApi'

/** Where the orbit sends the person: one section, or every section's guesses ("推測"). */
export type SelfTarget = { category?: string; guesses?: boolean; review?: boolean }

/** The orbit's memory item ids: m-PROFILE … m-LANGUAGE, and memory-guesses. Anything else: null. */
export function targetForOrbitItem(id: string): SelfTarget | null {
  if (id === 'memory-guesses') return { guesses: true }
  return id.startsWith('m-') ? { category: id.slice(2) } : null
}

import type { BadgeTone } from '../../../components/Badge'

/** How each badge reads: the person's words (warm), confirmed (green), Sai's inference (not settled: dashed). */
export const ITEM_BADGE: Record<'said' | 'confirmed' | 'inferred', { tone: BadgeTone; dashed?: boolean }> = {
  said: { tone: 'warning' },
  confirmed: { tone: 'success' },
  inferred: { tone: 'accent', dashed: true },
}

/** The badge under an item: the person's own words, a confirmed inference, or Sai's inference. */
export function itemBadge(item: Pick<SelfDocItem, 'origin' | 'lifecycle' | 'needs_reconfirmation'>): 'said' | 'confirmed' | 'inferred' {
  if (item.origin !== 'INFERRED') return 'said'
  return item.lifecycle === 'CONFIRMED' && !item.needs_reconfirmation ? 'confirmed' : 'inferred'
}

export type Evidence =
  | { kind: 'turn'; text: string; date: string; threadId: string; messageId: string }
  | { kind: 'daily' }
  | { kind: 'missing' }

/** PC-EVIDENCE-001: why Sai holds an item, the person's words, the daily review, or a turn that is gone. null: nothing to show. */
export function evidenceOf(src: SelfDocItem['source']): Evidence | null {
  const turn = src.turn
  if (turn?.state === 'found') return { kind: 'turn', text: turn.text, date: localDate(turn.at), threadId: turn.thread_id, messageId: turn.message_id }
  if (src.daily_review) return { kind: 'daily' }
  return turn?.state === 'missing' ? { kind: 'missing' } : null
}

/** YYYY-MM-DD in the person's own time zone. */
export const localDate = (iso: string) => {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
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

/** Where an item came from, in one line: its thread, its runs, or how it was written. */
export function sourceLine(t: (key: string, opts?: Record<string, unknown>) => string, src: SelfDocItem['source']): string {
  return src.thread_title ? t('item.sourceThread', { title: src.thread_title })
    : src.run_count ? t('item.sourceRuns', { count: src.run_count })
    : t(src.origin === 'INFERRED' ? 'item.sourceInferred' : 'item.sourceManual')
}

const STYLE_PREFIX = '風格參考圖（style reference image）：'
const IMAGE_EXT = ['.png', '.jpg', '.jpeg', '.gif', '.webp']

/** A relative image path inside a collection. Anything that could leave that tree is not one. */
export function relativeImagePath(path: string): boolean {
  if (!path || path.startsWith('/') || path.includes('\\')) return false
  const parts = path.split('/')
  if (parts[0].includes(':') || parts.some((part) => part === '' || part === '.' || part === '..')) return false
  const ext = path.slice(path.lastIndexOf('.')).toLowerCase()
  return IMAGE_EXT.includes(ext)
}

/**
 * An imported style image, read from metadata. `generated` is true while the stored sentence is still the
 * import sentence, so a correction the person wrote stays on the card. Nothing here rewrites the item.
 */
export function styleReference(item: Pick<SelfDocItem, 'content' | 'metadata'>): { folder: string; generated: boolean } | null {
  const path = item.metadata?.collection_path
  if (item.metadata?.source !== 'collection_intake' || typeof path !== 'string' || !relativeImagePath(path)) return null
  const folder = path.includes('/') ? path.slice(0, path.indexOf('/')) : ''
  return { folder, generated: item.content === `${STYLE_PREFIX}${path}` }
}

type Copy = (key: string, opts?: Record<string, unknown>) => string

/** The card title for an unedited import: 風格參考圖, plus the folder name when the path has one. */
export function styleHeading(t: Copy, folder: string): string {
  return folder ? t('item.styleTitleFolder', { folder }) : t('item.styleTitle')
}

/** 匯入自「…」資料夾. The stored provenance line is left as it was. */
export function styleSourceLine(t: Copy, folder: string): string {
  return folder ? t('item.styleSource', { folder }) : t('item.styleSourceBare')
}
