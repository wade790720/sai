import { useState } from 'react'
import type { KeyboardEvent } from 'react'

/** The rows on screen: the server list, or a move that has not been confirmed yet. */
export function useDraftRows<T>(incoming: readonly T[], sig: string) {
  const [draft, setDraft] = useState<{ sig: string; rows: readonly T[] } | null>(null)
  const rows = draft?.sig === sig ? draft.rows : incoming
  return {
    rows,
    replace(next: readonly T[]) { setDraft({ sig, rows: next }) },
    revert() { setDraft(null) },
  }
}

/** `items` with the row at `from` moved to `to`. Null when the move goes nowhere. */
export function moved<T>(items: readonly T[], from: number, to: number): T[] | null {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return null
  const next = items.slice()
  const [row] = next.splice(from, 1)
  next.splice(to, 0, row)
  return next
}

/** Arrow keys reorder. Enter and Space stay with the button's click, which picks the row up. */
export function orderKeyDown(event: KeyboardEvent, index: number, count: number, move: (to: number) => void) {
  if (event.key === 'ArrowUp' && index > 0) {
    event.preventDefault()
    move(index - 1)
  } else if (event.key === 'ArrowDown' && index + 1 < count) {
    event.preventDefault()
    move(index + 1)
  }
}

export type DropHit = { kind: 'shelf'; domain: string; topic: string } | { kind: 'index'; index: number; domain: string }

/**
 * What sits under a pointer. A topic drag only lands on another topic row.
 * A source drag lands on a directory shelf first, then on another source row.
 */
export function dropTarget(x: number, y: number, list: 'topics' | 'sources'): DropHit | null {
  const el = document.elementFromPoint(x, y)
  if (!el) return null
  if (list === 'sources') {
    const shelf = el.closest('[data-drop-domain]')
    if (shelf instanceof HTMLElement && shelf.dataset.dropDomain) {
      return { kind: 'shelf', domain: shelf.dataset.dropDomain, topic: shelf.dataset.dropTopic ?? '' }
    }
  }
  const row = el.closest('[data-order-index]')
  if (row instanceof HTMLElement && row.dataset.orderKind === list && row.dataset.orderIndex !== undefined) {
    const index = Number(row.dataset.orderIndex)
    if (Number.isInteger(index)) return { kind: 'index', index, domain: row.dataset.orderDomain ?? '' }
  }
  return null
}

const PLACE_CODES = new Set(['name_too_long', 'no_free_domain_code', 'no_free_topic_code'])

/** The sentence for a failed reshelve. Anything else is the generic line. */
export function placeErrorKey(code: string | null): string {
  if (code === 'name_too_long') return 'library.moveTooLong'
  if (code && PLACE_CODES.has(code)) return `library.noCode.${code}`
  return 'library.placeFailed'
}
