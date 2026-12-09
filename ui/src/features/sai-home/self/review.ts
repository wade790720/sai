import type { SelfDocItem } from '../../../lib/runtimeApi'

export type ReviewKey = 'up' | 'down' | 'confirm' | 'reject' | 'rewrite'

/** The shortcut a key press means. Typing in a field, or a key with Ctrl / Alt / Meta, is never a shortcut. */
export function reviewKey(e: { key: string; ctrlKey?: boolean; altKey?: boolean; metaKey?: boolean; target?: EventTarget | null }): ReviewKey | null {
  if (e.ctrlKey || e.altKey || e.metaKey) return null
  const el = e.target as HTMLElement | null
  const typing = el && ((el.tagName === 'INPUT' && (el as HTMLInputElement).type !== 'checkbox') || el.tagName === 'TEXTAREA' || el.isContentEditable)
  if (typing) return null
  switch (e.key) {
    case 'ArrowUp': return 'up'
    case 'ArrowDown': return 'down'
    case 'y': case 'Y': return 'confirm'
    case 'n': case 'N': return 'reject'
    case 'e': case 'E': return 'rewrite'
    default: return null
  }
}

/** The focused id after a move, kept inside the list. */
export function moveFocus(ids: string[], current: string | null, delta: number): string | null {
  if (ids.length === 0) return null
  const at = current ? ids.indexOf(current) : -1
  if (at < 0) return ids[0]
  return ids[Math.min(ids.length - 1, Math.max(0, at + delta))]
}

/** After `done` leaves the list: focus the item that took its place, or the new last one. */
export function focusAfter(before: string[], after: string[], done: string): string | null {
  if (after.length === 0) return null
  const at = before.indexOf(done)
  return after[Math.min(Math.max(at, 0), after.length - 1)]
}

/** An import's own words for where the item came from, or null: the item is not from an import. */
export function importOrigin(item: SelfDocItem): { month: string | null } | null {
  const path = item.metadata?.collection_path
  const signals = item.metadata?.signals
  if (item.metadata?.source !== 'collection_intake' || !Array.isArray(signals) || !signals.includes('instagram_export')) return null
  return { month: typeof path === 'string' ? /(\d{4}-\d{2})\.md$/.exec(path)?.[1] ?? null : null }
}
