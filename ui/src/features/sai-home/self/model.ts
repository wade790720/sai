import type { SelfDocItem } from '../../../lib/runtimeApi'

export type SelfTarget = { category?: string; guesses?: boolean; review?: boolean }

export function targetForOrbitItem(id: string): SelfTarget | null {
  if (id === 'memory-guesses') return { guesses: true }
  return id.startsWith('m-') ? { category: id.slice(2) } : null
}

import type { BadgeTone } from '../../../components/Badge'

export const ITEM_BADGE: Record<'said' | 'confirmed' | 'admitted' | 'inferred', { tone: BadgeTone; dashed?: boolean }> = {
  said: { tone: 'warning' },
  confirmed: { tone: 'success' },
  admitted: { tone: 'success' },
  inferred: { tone: 'accent', dashed: true },
}

export function itemBadge(item: Pick<SelfDocItem, 'origin' | 'lifecycle' | 'needs_reconfirmation'>): 'said' | 'confirmed' | 'admitted' | 'inferred' {
  if (item.lifecycle === 'ADMITTED') return 'admitted'
  if (item.origin !== 'INFERRED') return 'said'
  return item.lifecycle === 'CONFIRMED' && !item.needs_reconfirmation ? 'confirmed' : 'inferred'
}

export type Evidence =
  | { kind: 'turn'; text: string; date: string; threadId: string; messageId: string }
  | { kind: 'daily' }
  | { kind: 'missing' }

export function evidenceOf(src: SelfDocItem['source']): Evidence | null {
  const turn = src.turn
  if (turn?.state === 'found') return { kind: 'turn', text: turn.text, date: localDate(turn.at), threadId: turn.thread_id, messageId: turn.message_id }
  if (src.daily_review) return { kind: 'daily' }
  return turn?.state === 'missing' ? { kind: 'missing' } : null
}

export const localDate = (iso: string) => {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso.slice(0, 10) : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export type NarrativePart = { text: string } | { cite: number; id: string }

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
  const folder = importFolder(item)
  if (folder === null || typeof path !== 'string' || !relativeImagePath(path)) return null
  return { folder, generated: item.content === `${STYLE_PREFIX}${path}` }
}

/** The top folder of a file imported from a folder (「喜歡的貼文風格」), '' for a file at the top, null when the item was not imported from one. */
export function importFolder(item: Pick<SelfDocItem, 'metadata'>): string | null {
  const path = item.metadata?.collection_path
  if (item.metadata?.source !== 'collection_intake' || typeof path !== 'string' || !path) return null
  return path.includes('/') ? path.slice(0, path.indexOf('/')) : ''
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

/**
 * Star-map 「你」 wording for an unedited style import: the same title and source line
 * the preference card shows. Returns null when the stored sentence is not that import.
 */
export function styleYouDisplay(item: Pick<SelfDocItem, 'content' | 'metadata'>, t: Copy): { text: string; tip: string } | null {
  const style = styleReference(item)
  if (!style?.generated) return null
  const text = styleHeading(t, style.folder)
  return { text, tip: `${text} · ${styleSourceLine(t, style.folder)}` }
}
