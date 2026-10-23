import type { ConversationMessage } from '../../../lib/runtimeApi'

/**
 * Chat anchors (SPEC excerpt.anchor): start/end are offsets in the RENDERED
 * text of one message body, i.e. its text nodes joined in order (what
 * Range.toString() returns). The string functions here carry the logic and
 * are unit tested; the DOM helpers below only collect text nodes.
 */

/** Same rule as the runtime's collapse(): " ".join(text.split()). */
export const collapseWs = (text: string) => text.split(/\s+/).filter(Boolean).join(' ')

/** sha256 hex of the whitespace-collapsed quote. The server recomputes it anyway. */
export async function quoteHash(quote: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(collapseWs(quote)))
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, '0')).join('')
}

const isWs = (ch: string) => /\s/.test(ch)

/**
 * Where a saved quote is in the rendered text now. Whitespace is ignored when
 * comparing: a selection's text breaks lines between blocks, raw text nodes do not.
 * 1. the stored offsets still hold the quote → those offsets, trimmed of edge whitespace;
 * 2. else the first occurrence of the quote;
 * 3. else null (the message changed; draw nothing).
 */
export function locateQuote(text: string, quote: string, start?: number, end?: number): { start: number; end: number } | null {
  const needle = [...quote].filter((ch) => !isWs(ch)).join('')
  if (!needle) return null
  if (start !== undefined && end !== undefined && start >= 0 && start < end && end <= text.length) {
    if ([...text.slice(start, end)].filter((ch) => !isWs(ch)).join('') === needle) {
      let s = start, e = end
      while (isWs(text[s])) s++
      while (e > s && isWs(text[e - 1])) e--
      return { start: s, end: e }
    }
  }
  // Code units, not code points: DOM offsets count UTF-16 units too.
  const map: number[] = []
  let stripped = ''
  for (let i = 0; i < text.length; i++) {
    if (isWs(text[i])) continue
    stripped += text[i]
    map.push(i)
  }
  const at = stripped.indexOf(needle)
  return at < 0 ? null : { start: map[at], end: map[at + needle.length - 1] + 1 }
}

/** Which text node holds `offset`, given the node lengths in order. At a boundary a
 *  start belongs to the next node and an end to the previous one. */
export function pointAt(lengths: number[], offset: number, isEnd: boolean): { index: number; offset: number } | null {
  let base = 0
  for (let i = 0; i < lengths.length; i++) {
    const next = base + lengths[i]
    if (offset < next || (offset === next && (isEnd || i === lengths.length - 1))) return { index: i, offset: offset - base }
    base = next
  }
  return null
}

// Local rows (`pending-…`, `assistant-<run_id>`) have no server id until the thread is re-read.
export const isServerMessageId = (id: string) => !id.startsWith('pending-') && !id.startsWith('assistant-')

/**
 * Server ids for local rows, aligned from the newest message back (the thread
 * detail may hold only the tail). A pair counts only when the role matches and
 * the run id (Sai) or the text (the person) is the same.
 */
export function matchServerIds(local: ConversationMessage[], server: ConversationMessage[]): Record<string, string> {
  const out: Record<string, string> = {}
  for (let k = 1; k <= Math.min(local.length, server.length); k++) {
    const l = local[local.length - k], s = server[server.length - k]
    if (l.role !== s.role) break
    const same = l.run_id ? l.run_id === s.run_id : l.content.trim() === s.content.trim()
    if (!same) break
    if (!isServerMessageId(l.id)) out[l.id] = s.id
  }
  return out
}

// ── DOM helpers (browser only) ──

function textNodes(root: Node): Text[] {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const out: Text[] = []
  for (let n = walker.nextNode(); n; n = walker.nextNode()) out.push(n as Text)
  return out
}

/** Offset of (node, off) in root's rendered text. */
export function textOffset(root: Node, node: Node, off: number): number {
  const r = document.createRange()
  r.setStart(root, 0)
  r.setEnd(node, off)
  return r.toString().length
}

/** A live Range over [start, end) of root's rendered text, or null. */
export function rangeFor(root: Node, start: number, end: number): Range | null {
  const nodes = textNodes(root)
  const lengths = nodes.map((n) => n.data.length)
  const a = pointAt(lengths, start, false), b = pointAt(lengths, end, true)
  if (!a || !b) return null
  const r = document.createRange()
  r.setStart(nodes[a.index], a.offset)
  r.setEnd(nodes[b.index], b.offset)
  return r
}
