import type { Element, ElementContent, Nodes, Root } from 'hast'
import Markdown from 'react-markdown'
import remarkCjkFriendly from 'remark-cjk-friendly'
import remarkGfm from 'remark-gfm'
import { PIECE, piecesOf } from './textPieces'

export const PLUGINS = [remarkGfm, remarkCjkFriendly]

/** The limits of `_too_big_to_draw` in sai/runtime/routes/library.py. A quoted passage comes without that check. */
const MAX_CHARS = 300_000
const MAX_CELLS = 15_000
/** Elements inside each other. A tab dies on a few thousand, and nobody can read a hundred. */
const MAX_DEPTH = 100
/** Elements in one answer, so that one answer is a short piece of work for the page. */
const PART = 1000

export type Plain = 'length' | 'table' | 'failed'
/**
 * One answer of the worker: more elements for a place on the page, or why all of it stays plain text.
 * Place 0 is the document. An element too large for one answer holds `<slot id="n">`, and place n fills after it.
 * `deep`: some blocks of the document are plain text.
 */
export type Part = { place: number; nodes: ElementContent[]; deep: boolean; last: boolean } | { plain: Plain }

interface Tree { type: string; children?: Tree[]; align?: unknown[] }

function cellsOf(root: Tree): number {
  let cells = 0
  const open = [root]
  for (let node = open.pop(); node; node = open.pop()) {
    if (node.type === 'table') cells += (node.children?.length ?? 0) * (node.align?.length ?? 0)
    for (const child of node.children ?? []) open.push(child)
  }
  return cells
}

/** How deep the elements of a block stand in each other. */
function depthOf(block: Nodes): number {
  let depth = 0
  const open: [Nodes, number][] = [[block, 1]]
  for (let next = open.pop(); next; next = open.pop()) {
    const [node, at] = next
    if (!('children' in node)) continue
    depth = Math.max(depth, at)
    for (const child of node.children) open.push([child, at + 1])
  }
  return depth
}

const BLOCKS = new Set(['p', 'ul', 'ol', 'li', 'blockquote', 'pre', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'section'])
const isBlock = (node: Nodes) => node.type === 'element' && BLOCKS.has(node.tagName)

/** The room a node takes in its line, in characters. A picture shows as its words and its address. */
function lengthOf(node: Nodes): number {
  if ('value' in node) return node.value.length
  if (node.type !== 'element') return 0
  return node.children.reduce((sum, child) => sum + lengthOf(child), node.tagName === 'img' ? 100 : 1)
}

/** Text and inline marks in groups of at most `PIECE` characters. A mark that is longer goes on in the next group. */
function grouped(nodes: ElementContent[]): ElementContent[][] {
  const groups: ElementContent[][] = [[]]
  let length = 0
  const put = (node: ElementContent) => {
    const own = lengthOf(node)
    if (length > 0 && length + own > PIECE) { groups.push([]); length = 0 }
    groups.at(-1)!.push(node)
    length += own
  }
  for (const node of nodes) {
    if (lengthOf(node) <= PIECE) put(node)
    else if ('value' in node) piecesOf(node.value).forEach((value) => put({ ...node, value }))
    else grouped(node.children).forEach((children) => put({ ...node, children }))
  }
  return groups
}

/** Puts each run of text that is too long for the browser into pieces. */
function inPieces(children: ElementContent[]): ElementContent[] {
  const out: ElementContent[] = []
  let run: ElementContent[] = []
  const flush = () => {
    if (run.reduce((sum, node) => sum + lengthOf(node), 0) <= PIECE) out.push(...run)
    else out.push(...grouped(run).map((group): Element => ({ type: 'element', tagName: 'span', properties: { className: ['lpiece'] }, children: group })))
    run = []
  }
  for (const node of children) {
    if (!isBlock(node)) { run.push(node); continue }
    flush()
    out.push(node)
  }
  flush()
  return out
}

/** Cuts the long text in a block, takes off the positions, and answers how many elements each one holds. */
function prepare(node: ElementContent, sizes: Map<ElementContent, number>): number {
  delete node.position
  let size = 0
  if (node.type === 'element') {
    size = 1
    if (isBlock(node) && node.tagName !== 'pre') node.children = inPieces(node.children)
    for (const child of node.children) size += prepare(child, sizes)
  }
  sizes.set(node, size)
  return size
}

const TABLE = new Set(['table', 'thead', 'tbody', 'tr'])

/** The elements in groups of about `limit`, in the order of the document. */
function* placed(root: ElementContent[], sizes: Map<ElementContent, number>, limit: number): Generator<{ place: number; nodes: ElementContent[] }, void> {
  let places = 0
  function* fill(place: number, children: ElementContent[]): Generator<{ place: number; nodes: ElementContent[] }, void> {
    let nodes: ElementContent[] = []
    let size = 0
    for (const node of children) {
      const own = sizes.get(node) ?? 0
      const large = own > limit && node.type === 'element'
      if (size > 0 && !large && size + own > limit) { yield { place, nodes }; nodes = []; size = 0 }
      size += own
      if (!large) { nodes.push(node); continue }
      const id = ++places
      nodes.push({ ...node, children: [{ type: 'element', tagName: 'slot', properties: { id: String(id) }, children: [] }] })
      yield { place, nodes }
      nodes = []
      size = 0
      // A table may hold no text of its own, not even a line end.
      yield* fill(id, TABLE.has(node.tagName) ? node.children.filter((child) => child.type === 'element') : node.children)
    }
    if (nodes.length) yield { place, nodes }
  }
  yield* fill(0, root)
}

/** The Markdown of a source as the elements to draw, a part at a time. Runs in a worker, because a parser can take minutes on a small file. */
export function* partsOf(markdown: string, limit = PART): Generator<Part, void> {
  if (markdown.replace(/data:image\/[^\s)>]+/g, '').length > MAX_CHARS) { yield { plain: 'length' }; return }
  let cells = 0
  let root: Root = { type: 'root', children: [] }
  const count = () => (tree: Tree) => {
    cells = cellsOf(tree)
    // The columns of the header fill every row, so the elements of a small file can take all the memory there is.
    if (cells > MAX_CELLS) return { type: 'root', children: [] }
  }
  const keep = () => (tree: Root): Root => { root = tree; return { type: 'root', children: [] } }
  Markdown({ children: markdown, remarkPlugins: [...PLUGINS, count], rehypePlugins: [keep] })
  if (cells > MAX_CELLS) { yield { plain: 'table' }; return }

  let deep = false
  const sizes = new Map<ElementContent, number>()
  const blocks: ElementContent[] = []
  for (const block of inPieces(root.children as ElementContent[])) {
    if (depthOf(block) <= MAX_DEPTH) { blocks.push(block); continue }
    const { start, end } = block.position ?? {}
    if (start?.offset === undefined || end?.offset === undefined) { yield { plain: 'failed' }; return }
    blocks.push({ type: 'element', tagName: 'div', properties: {}, children: [{ type: 'text', value: markdown.slice(start.offset, end.offset) }] })
    deep = true
  }
  for (const block of blocks) prepare(block, sizes)
  let held: { place: number; nodes: ElementContent[] } = { place: 0, nodes: [] }
  for (const part of placed(blocks, sizes, limit)) {
    if (held.nodes.length) yield { ...held, deep, last: false }
    held = part
  }
  yield { ...held, deep, last: true }
}
