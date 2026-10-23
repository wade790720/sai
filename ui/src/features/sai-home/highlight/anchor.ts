import type { ConversationMessage } from '../../../lib/runtimeApi'
import type { LiveAnchor } from './Sticky'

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

/** The text a citation chip draws ("[5]"): not part of what was said, and the
 *  runtime drops it too. Ignored when locating a quote, like whitespace. */
const CHIP = /\[\d{1,3}\]/g

/** For each code unit of text: is it whitespace or chip text? */
function ignored(text: string): boolean[] {
  const out = Array.from({ length: text.length }, (_, i) => isWs(text[i]))
  for (const m of text.matchAll(CHIP)) out.fill(true, m.index, m.index + m[0].length)
  return out
}
const squash = (text: string) => text.replace(CHIP, '').replace(/\s+/g, '')

/**
 * Where a saved quote is in the rendered text now. Whitespace and chip text are
 * ignored when comparing: a selection's text breaks lines between blocks, raw
 * text nodes do not, and a quote is saved without its chips.
 * 1. the stored offsets still hold the quote → those offsets, trimmed of edge whitespace;
 * 2. else the first occurrence of the quote;
 * 3. else null (the message changed; draw nothing).
 */
export function locateQuote(text: string, quote: string, start?: number, end?: number): { start: number; end: number } | null {
  const needle = squash(quote)
  if (!needle) return null
  if (start !== undefined && end !== undefined && start >= 0 && start < end && end <= text.length) {
    if (squash(text.slice(start, end)) === needle) {
      let s = start, e = end
      while (isWs(text[s])) s++
      while (e > s && isWs(text[e - 1])) e--
      return { start: s, end: e }
    }
  }
  // Code units, not code points: DOM offsets count UTF-16 units too.
  const skip = ignored(text)
  const map: number[] = []
  let stripped = ''
  for (let i = 0; i < text.length; i++) {
    if (skip[i]) continue
    stripped += text[i]
    map.push(i)
  }
  const at = stripped.indexOf(needle)
  return at < 0 ? null : { start: map[at], end: map[at + needle.length - 1] + 1 }
}

/** Page decorations inside a message body that are not what was said. */
const DECORATION = '.sai-cite, button, [aria-hidden="true"]'
const BLOCK = /^(P|LI|H[1-6]|BLOCKQUOTE|PRE|TR|TD|TH|DIV|UL|OL|TABLE|DT|DD)$/

/**
 * The quote for a selection: the selected nodes' text without citation chips
 * (or an open chip preview) and other decorations. Each block or <br> starts a
 * new line, as in the source, so the runtime can drop a line-start "6." on both
 * sides; other whitespace is collapsed. Pass range.cloneContents().
 */
export function quoteText(node: Node): string {
  const walk = (n: Node): string => {
    if (n.nodeType === 3) return (n as Text).data
    if (n.nodeName === 'BR') return '\n'
    if (n.nodeType === 1 && (n as Element).matches(DECORATION)) return ''
    const inner = Array.from(n.childNodes, walk).join('')
    return n.nodeType === 1 && BLOCK.test(n.nodeName) ? `\n${inner}\n` : inner
  }
  return walk(node).replace(/[^\S\n]+/g, ' ').replace(/ *\n[\s]*/g, '\n').trim()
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

// ── Live anchors: where a sticky note's mark is now (chat and video) ──

const elOf = (n: Node) => (n instanceof Element ? n : n.parentElement)
/** A Range's rect now (its line `i` when given), or null once its text has left the page. */
const rangeRect = (r: Range | undefined, i = -1) => (r && !r.collapsed && r.startContainer.isConnected ? (r.getClientRects()[i] ?? r.getBoundingClientRect()) : null)
/** Follows a Range; `get` is re-read each time, so a repainted mark keeps working. `body` selects the element whose reflow moves it. */
export const followRange = (get: () => Range | undefined, body: string, i = -1): LiveAnchor => {
  const r = get()
  return { rect: () => rangeRect(get(), i), observe: r ? elOf(r.startContainer)?.closest(body) : null }
}
/** Follows an element (a pin) until it leaves the page. */
export const followElement = (el: Element, body: string): LiveAnchor => ({ rect: () => (el.isConnected ? el.getBoundingClientRect() : null), observe: el.closest(body) })
