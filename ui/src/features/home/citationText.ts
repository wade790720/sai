/** Citation marker text prep for MarkdownMessage (RUNTIME-CHAT-001 / 001.1 / 001.2). */

/** Numeric citation not already a markdown link (with the spaces before it).
 *  (?<![ \t]) starts a try only at the start of a space run: linear on long runs. */
const BARE_CITE = /(?<![ \t])([ \t]*)\[(\d+)\](?!\()/g
/** Legacy / model leftovers the runtime should have stripped — belt and braces.
 *  The spaces before a leak go with it; other whitespace is kept (nested lists).
 *  The body has any length and may hold short [..] groups, but stops at any
 *  other "[" (same as the runtime's _LEAK_BODY): linear on unclosed openers. */
const INTERNAL_LEAK =
  /(?<![ \t])[ \t]*\[(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE)\s*\|[^\][]*(?:\[[^\][]{0,40}\][^\][]*)*\]/gi

// One definition of "code", mirrored line for line from
// sai/runtime/citations.py code_spans(); both layers run the cases in
// tests/fixtures/code_spans.json so they cannot drift. Linear time: one pass
// over the lines, one regex pass over each prose region.
const FENCE = /^([ \t]*)(`{3,}|~{3,})([^\n]*)$/
const INDENT = /^(?: {4}|\t)/
const QUOTE = / {0,3}> ?/y
const MARKER = /([ \t]*)([-*+]|\d{1,9}[.)])([ \t]+|$)/y
const THEMATIC = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/
const SETEXT = /^ {0,3}=+[ \t]*$/
const HEADING = /^ {0,3}#{1,6}(?:[ \t]|$)/
const TICKS_OR_BLANK = /`+|\n(?=[ \t]*(?:\r?\n|$))/g

const body = (line: string) => line.replace(/\n$/, '').replace(/\r$/, '')
const blank = (line: string) => /^[ \t]*$/.test(line)
const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** Ending column of `s` from `col`, a tab running to the next multiple of 4. */
function cols(s: string, col = 0): number {
  for (const ch of s) col = ch === '\t' ? col + 4 - (col % 4) : col + 1
  return col
}
const leadOf = (s: string) => s.length - s.replace(/^[ \t]+/, '').length
const leadCols = (s: string) => cols(s.slice(0, leadOf(s)))

/** Blockquote depth of a line (at most `limit`) and where its content starts. */
function quotes(line: string, limit: number | null): [number, number] {
  let depth = 0
  let off = 0
  while (limit === null || depth < limit) {
    QUOTE.lastIndex = off
    if (!QUOTE.exec(line)) break
    depth += 1
    off = QUOTE.lastIndex
  }
  return [depth, off]
}

/** ok[i] === THEMATIC.test(raw.slice(i)), in one backward pass: testing the
 *  regex at every list marker rescanned the rest of the line (quadratic on a
 *  run of "- " markers, PR #5 review). Mirrors the runtime's _thematic_suffixes. */
function thematicSuffixes(raw: string): boolean[] {
  const n = raw.length
  const ok: boolean[] = new Array(n + 1).fill(false)
  let mark: string | null = null // the one non-[ 	] char of raw[i:] ('' if mixed)
  let count = 0
  let first = n // first non-space index at or after i
  for (let i = n - 1; i >= 0; i--) {
    const c = raw[i]
    if (c !== ' ' && c !== '	') {
      mark = mark === null || mark === c ? c : ''
      count += 1
    }
    if (c !== ' ') first = i
    ok[i] = (mark === '-' || mark === '*' || mark === '_') && count >= 3 && first - i <= 3 && raw[first] === mark
  }
  return ok
}

/** A line's container prefix: blockquote `>` and list markers in any order.
 *  Returns [quote depth, content offset, quote-content offset, content column
 *  of the list item this line opens or null]. Columns are relative to the
 *  innermost quote's content. */
function prefix(raw: string, inList: boolean, itemCol: number): [number, number, number, number | null] {
  let depth = 0
  let off = 0
  let qstart = 0
  let col: number | null = null
  let scanCol = 0 // actual column at off, separate from the list content column
  const thematic = thematicSuffixes(raw)
  for (;;) {
    QUOTE.lastIndex = off
    if (QUOTE.exec(raw)) {
      depth += 1
      off = QUOTE.lastIndex
      qstart = off
      scanCol = 0
      col = null
      inList = false
      continue
    }
    if (thematic[off]) break
    MARKER.lastIndex = off
    const m = MARKER.exec(raw)
    if (!m) break
    const limit = inList && col === null ? itemCol + 3 : 3
    const markerCol = cols(m[1], scanCol)
    if (markerCol - scanCol > limit) break
    const markEnd = markerCol + m[2].length // markers are ASCII
    const after = cols(m[3], markEnd)
    col = m[3] && after - markEnd <= 4 ? after : markEnd + 1
    off = MARKER.lastIndex
    scanCol = after
    inList = true
    itemCol = col
  }
  return [depth, off, qstart, col]
}

/** [start, end) of each code region, close to CommonMark (mirrors the runtime's
 *  code_spans): a line's container prefix (blockquote `>` and list markers, in
 *  any order) is read first, so a fence may open on a list-item line; ``` / ~~~
 *  fences of 3+ (indent <= 3, any inside a list) closed by the same char at >=
 *  the length, indented at most 3 past the container; an unclosed fence runs to
 *  the end of the text, of its blockquote, or of its list item; indented code
 *  (4 columns past the container: the item's content column inside a list)
 *  only after a blank line, a heading, a thematic break or at the start of its
 *  container; inline spans of N backticks closed by exactly N, across single
 *  newlines, not a blank line. */
export function codeSpans(text: string): Array<[number, number]> {
  const spans: Array<[number, number]> = []
  const parts = text.split('\n')
  const lines = parts.slice(0, -1).map((x) => x + '\n')
  if (parts[parts.length - 1]) lines.push(parts[parts.length - 1])
  const n = lines.length
  let pos = 0
  let i = 0
  let prevBlank = true
  let inList = false
  let prose = 0
  let prevDepth = 0
  let itemCol = 0
  while (i < n) {
    const raw = body(lines[i])
    const [depth, off, qstart, col] = prefix(raw, inList, itemCol)
    const b0 = raw.slice(off)
    if (depth > prevDepth) {
      // a new blockquote starts its own blocks
      prevBlank = true
      inList = false
      itemCol = 0
    }
    prevDepth = depth
    if (col !== null) {
      inList = true
      itemCol = col
    }
    const isBlank = blank(b0)
    const k = leadOf(b0)
    const lead = col === null ? cols(raw.slice(qstart, off + k)) - cols(raw.slice(qstart, off)) : 0
    const need = inList ? itemCol + 4 : 4
    let fence = FENCE.exec(b0)
    if (fence && !inList && cols(fence[1]) > 3) fence = null
    if (fence && fence[2][0] === '`' && fence[3].includes('`')) fence = null
    let j: number
    let end: number
    let p: number
    if (col === null && prevBlank && !isBlank && lead >= need) {
      // the current line already qualifies; rescanning it can stop at once and never advance (RC2 D1)
      j = i + 1
      end = pos + raw.length
      p = pos + lines[i].length
      while (j < n) {
        const rb = body(lines[j])
        const [d, o] = quotes(rb, depth)
        const b = rb.slice(o)
        if (d < depth || (!blank(b) && leadCols(b) < need)) break
        if (!blank(b)) end = p + rb.length
        p += lines[j].length
        j += 1
      }
    } else if (fence) {
      const mark = fence[2]
      const close = new RegExp(`^${escapeRe(mark[0])}{${mark.length},}[ \\t]*$`)
      const box = inList ? itemCol : 0
      j = i + 1
      p = pos + lines[i].length
      end = pos + raw.length
      let stopped = false
      while (j < n) {
        const rb = body(lines[j])
        const [d, o] = quotes(rb, depth)
        if (d < depth) {
          // the blockquote ended, and the fence with it
          stopped = true
          break
        }
        const b = rb.slice(o)
        const bl = leadCols(b)
        if (inList && !blank(b) && bl < box) {
          // the list item ended
          stopped = true
          break
        }
        end = p + rb.length
        p += lines[j].length
        j += 1
        if (bl <= box + 3 && close.test(b.slice(leadOf(b)))) {
          stopped = true
          break
        }
      }
      if (!stopped) end = text.length // unclosed: runs to the end of the text
    } else {
      if (!isBlank && col === null && prevBlank && inList && lead < itemCol) {
        // less indent than the item's content after a blank line: back out to
        // the parent item, or out of the list at column 0
        inList = lead > 0
        itemCol = lead
      }
      // not a paragraph: indented code may follow directly
      prevBlank = isBlank || HEADING.test(b0) || THEMATIC.test(b0) || (!prevBlank && SETEXT.test(b0))
      pos += lines[i].length
      i += 1
      continue
    }
    inlineSpans(text, prose, pos, spans)
    spans.push([pos, end])
    prose = end
    pos = p
    i = j
    prevBlank = true
  }
  inlineSpans(text, prose, text.length, spans)
  return spans
}
/** Backtick runs in one pass; each opener takes the next run of exactly its
 *  length in the same paragraph (a pointer per length only moves forward).
 *  Appends to `spans` (no spread: `push(...x)` overflows the call stack at
 *  about 125k spans). */
function inlineSpans(text: string, a: number, b: number, spans: Array<[number, number]>): void {
  const seg = text.slice(a, b)
  const runs: Array<[number, number, number, number]> = [] // start, length, paragraph, escaped
  let para = 0
  for (const m of seg.matchAll(TICKS_OR_BLANK)) {
    const s = m.index
    if (seg[s] === '\n') {
      para += 1
      continue
    }
    let slashes = 0
    while (s - slashes - 1 >= 0 && seg[s - slashes - 1] === '\\') slashes += 1
    runs.push([s, m[0].length, para, slashes % 2])
  }
  const byLen = new Map<number, number[]>()
  runs.forEach((run, idx) => {
    const list = byLen.get(run[1])
    if (list) list.push(idx)
    else byLen.set(run[1], [idx])
  })
  const ptr = new Map<number, number>()
  let r = 0
  while (r < runs.length) {
    const [s, length, p, escaped] = runs[r]
    const want = length - escaped // \` is a literal backtick; the rest of the run may still open
    const same = byLen.get(want) ?? []
    let q = ptr.get(want) ?? 0
    while (q < same.length && same[q] <= r) q += 1
    ptr.set(want, q)
    if (want && q < same.length && runs[same[q]][2] === p) {
      const c = runs[same[q]]
      spans.push([a + s + escaped, a + c[0] + c[1]])
      r = same[q] + 1
    } else {
      r += 1
    }
  }
}

/** Line starts of `s`, asked for in increasing order: linear overall. */
function lineStarts(s: string): (at: number) => number {
  let start = 0
  let next = s.indexOf('\n')
  return (at) => {
    while (next !== -1 && next < at) {
      start = next + 1
      next = s.indexOf('\n', start)
    }
    return start
  }
}

/** Delete each leak. A leak at the start of a line also takes the spaces after
 *  it, and the whole line when nothing else is on it: otherwise the removal
 *  could turn the rest into indented code (same rule as the runtime's _remove). */
function removeLeaks(s: string, startsLine: boolean): string {
  let out = ''
  let last = 0
  const lineOf = lineStarts(s)
  let line = -1
  let firstText = -1
  // end of the last deleted whole line, and whether the line before it was not paragraph text
  let goneAt = -1
  let goneAfterBreak = false
  for (const m of s.matchAll(INTERNAL_LEAK)) {
    let a = m.index
    let b = a + m[0].length
    const ls = lineOf(a)
    if (ls !== line) {
      line = ls
      firstText = ls
      while (firstText < s.length && (s[firstText] === ' ' || s[firstText] === '\t')) firstText += 1
    }
    if ((ls > 0 || startsLine) && a <= firstText) {
      while (b < s.length && (s[b] === ' ' || s[b] === '\t')) b += 1
      if (b === s.length || s[b] === '\r' || s[b] === '\n') {
        // the leak was the whole line
        a = Math.max(ls, last)
        b += s.startsWith('\r\n', b) ? 2 : b < s.length ? 1 : 0
        let afterBreak: boolean
        if (goneAt === ls) afterBreak = goneAfterBreak // the line before went too: inherit
        else if (ls === 0) afterBreak = true
        else afterBreak = blank(body(s.slice(s.lastIndexOf('\n', ls - 2) + 1, ls)))
        goneAt = b
        goneAfterBreak = afterBreak
        // The next line was this paragraph's continuation. After a blank line
        // with 4+ spaces it would turn into code; a paragraph's leading spaces do not render.
        if (afterBreak && INDENT.test(s.slice(b, b + 4))) {
          while (b < s.length && (s[b] === ' ' || s[b] === '\t')) b += 1
          goneAt = -1
        }
      }
    }
    out += s.slice(last, a)
    last = b
  }
  return out + s.slice(last)
}

/** Turn bare [1] into markdown links the custom `a` renderer intercepts.
 *  A space before a mark becomes a no-break space and U+2060 WORD JOINER
 *  glues the mark on, so it never wraps away from the text it cites (001.1).
 *  Code keeps its brackets: a link there would show as raw text (001.2).
 *  A `[1]: url` reference definition at a line start stays as written. */
export function injectCitationLinks(text: string): string {
  let out = ''
  let last = 0
  // labels of `[n]: url` definitions; `[text][n]` using one is a reference link, not a mark
  const defined = new Set([...text.matchAll(/^ {0,3}\[(\d+)\]:/gm)].map((m) => m[1]))
  const lineOf = lineStarts(text)
  // markers first, so `at` is still an offset into `text`
  const prose = (from: number, to: number) =>
    removeLeaks(
      text.slice(from, to).replace(BARE_CITE, (all: string, sp: string, n: string, at: number) => {
        const abs = from + at
        const ls = lineOf(abs)
        const isDefinition =
          text[abs + all.length] === ':' && abs - ls + sp.length <= 3 && /^ *$/.test(text.slice(ls, abs) + sp)
        const isReference = !sp && text[abs - 1] === ']' && defined.has(n)
        return isDefinition || isReference ? all : `${sp ? '\u00a0' : ''}\u2060[${n}](#sai-cite-${n})`
      }),
      from === 0 || text[from - 1] === '\n',
    )
  for (const [start, end] of codeSpans(text)) {
    out += prose(last, start) + text.slice(start, end)
    last = end
  }
  return out + prose(last, text.length)
}
