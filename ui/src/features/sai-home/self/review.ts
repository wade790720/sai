import {
  runtimeConfirmSelfItem, runtimeCorrectContext, runtimeDeleteContext, runtimeRejectSelfItem, runtimeSelfDocument,
  type SelfDocItem, type SelfDocument,
} from '../../../lib/runtimeApi'

/**
 * PC-REVIEW-001: the simple review screen for Personal Context candidates.
 * Self-contained on purpose: the v2 hypothesis contract (ADR-084) will absorb or replace it.
 */
export type ReviewGroup = { category: string; items: SelfDocItem[] }

/** CANDIDATE items only, in the document's category order; empty categories are left out. */
export function reviewGroups(doc: SelfDocument): ReviewGroup[] {
  return doc.sections
    .map((s) => ({ category: s.category, items: s.candidates.filter((i) => i.lifecycle === 'CANDIDATE') }))
    .filter((g) => g.items.length > 0)
}

/**
 * What the review list reads and writes. The default is the Personal Context API;
 * the claims contract (SAI-311) can supply another source without a change to the screen.
 */
export type ReviewSource = {
  load(): Promise<ReviewGroup[]>
  confirm(id: string): Promise<unknown>
  reject(id: string): Promise<unknown>
  correct(id: string, content: string, title?: string): Promise<unknown>
  putAway(id: string): Promise<unknown>
}

export const personalContextSource: ReviewSource = {
  load: async () => reviewGroups(await runtimeSelfDocument()),
  confirm: (id) => runtimeConfirmSelfItem(id),
  reject: (id) => runtimeRejectSelfItem(id),
  correct: (id, content, title) => runtimeCorrectContext(id, content, title),
  putAway: (id) => runtimeDeleteContext(id),
}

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
