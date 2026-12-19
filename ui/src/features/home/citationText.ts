// (?<![ \t]) starts a try only at the start of a space run, so the backtracking engine stays linear on long runs.
const BARE_CITE = /(?<![ \t])([ \t]*)\[(\d+)\](?!\()/g
// The body stops at any other "[", so the backtracking engine stays linear on unclosed openers.
const INTERNAL_LEAK =
  /(?<![ \t])[ \t]*\[(?:SOURCE|EVIDENCE|CLAIM|CONCEPT|CASE|PRINCIPLE)\s*\|[^\][]*(?:\[[^\][]{0,40}\][^\][]*)*\]/gi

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

function cols(s: string, col = 0): number {
  for (const ch of s) col = ch === '\t' ? col + 4 - (col % 4) : col + 1
  return col
}
const leadOf = (s: string) => s.length - s.replace(/^[ \t]+/, '').length
const leadCols = (s: string) => cols(s.slice(0, leadOf(s)))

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

function thematicSuffixes(raw: string): boolean[] {
  const n = raw.length
  const ok: boolean[] = new Array(n + 1).fill(false)
  let mark: string | null = null
  let count = 0
  let first = n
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

function prefix(raw: string, inList: boolean, itemCol: number): [number, number, number, number | null] {
  let depth = 0
  let off = 0
  let qstart = 0
  let col: number | null = null
  let scanCol = 0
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
    const markEnd = markerCol + m[2].length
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
      // RC2 D1: start past the current line; rescanning it could stop at once and never advance.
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
          stopped = true
          break
        }
        const b = rb.slice(o)
        const bl = leadCols(b)
        if (inList && !blank(b) && bl < box) {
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
      if (!stopped) end = text.length
    } else {
      if (!isBlank && col === null && prevBlank && inList && lead < itemCol) {
        inList = lead > 0
        itemCol = lead
      }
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
// Appends to `spans` in place: `push(...x)` overflows the call stack at about 125k spans.
function inlineSpans(text: string, a: number, b: number, spans: Array<[number, number]>): void {
  const seg = text.slice(a, b)
  const runs: Array<[number, number, number, number]> = []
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
    const want = length - escaped // CommonMark: \` is a literal backtick; the rest of the run may still open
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

function removeLeaks(s: string, startsLine: boolean): string {
  let out = ''
  let last = 0
  const lineOf = lineStarts(s)
  let line = -1
  let firstText = -1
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
        a = Math.max(ls, last)
        b += s.startsWith('\r\n', b) ? 2 : b < s.length ? 1 : 0
        let afterBreak: boolean
        if (goneAt === ls) afterBreak = goneAfterBreak
        else if (ls === 0) afterBreak = true
        else afterBreak = blank(body(s.slice(s.lastIndexOf('\n', ls - 2) + 1, ls)))
        goneAt = b
        goneAfterBreak = afterBreak
        // CommonMark: after a blank line, 4+ leading spaces start indented code; on a paragraph line they do not render.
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

const BARE_STREAM = /(?<![ \t])[ \t]*\[(\d{1,3})\](?![(:])/g

/** Streamed drafts still carry catalog [S#]. Show the same first-appearance
 *  [n] the finished answer will store, so the numbers do not jump.
 *  A draft numbers only ids in this turn's catalog, and hides a bare [n]
 *  that finalize will drop. */
export function appearanceCiteNumbers(
  text: string,
  opts?: { catalogIds?: readonly string[]; draft?: boolean },
): string {
  if (!text) return text
  const draft = Boolean(opts?.draft)
  const allowed = opts?.catalogIds
    ? new Set(opts.catalogIds.map((id) => id.toUpperCase()))
    : null
  if (!draft && !/[[【［]S\d/i.test(text)) return text
  const seen = new Map<string, string>()
  let next = 1
  const token = /[[【［]S(\d+)[\]】］]/gi
  const rewrite = (seg: string) => {
    const bare = draft ? seg.replace(BARE_STREAM, '') : seg
    return bare.replace(token, (_all, num: string) => {
      const key = `S${num}`.toUpperCase()
      if (allowed && !allowed.has(key)) return ''
      let n = seen.get(key)
      if (!n) {
        n = String(next)
        next += 1
        seen.set(key, n)
      }
      return `[${n}]`
    })
  }
  let out = ''
  let last = 0
  for (const [start, end] of codeSpans(text)) {
    out += rewrite(text.slice(last, start)) + text.slice(start, end)
    last = end
  }
  return out + rewrite(text.slice(last))
}

/** Turn bare [1] into markdown links the custom `a` renderer intercepts.
 *  A space before a mark becomes a no-break space and U+2060 WORD JOINER
 *  glues the mark on, so it never wraps away from the text it cites (001.1).
 *  Code keeps its brackets: a link there would show as raw text (001.2).
 *  A `[1]: url` reference definition at a line start stays as written. */
export function injectCitationLinks(text: string): string {
  let out = ''
  let last = 0
  // CommonMark: `[text][n]` naming a `[n]: url` definition is a reference link, not a mark.
  const defined = new Set([...text.matchAll(/^ {0,3}\[(\d+)\]:/gm)].map((m) => m[1]))
  const lineOf = lineStarts(text)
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
