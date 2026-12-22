import { esc } from './html.ts'

type Run = { t: '=' | '-' | '+'; s: string }

/** Character diff of two texts as escaped HTML with `<del>` and `<ins>`. */
export function diff(before: string, after: string): string {
  const a = [...before], b = [...after], n = a.length, m = b.length
  const dp = Array.from({ length: n + 1 }, () => new Int16Array(m + 1))
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1])
  const raw: Run[] = []
  const push = (t: Run['t'], c: string) => {
    const last = raw[raw.length - 1]
    if (last && last.t === t) last.s += c
    else raw.push({ t, s: c })
  }
  let i = 0, j = 0
  while (i < n && j < m) {
    if (a[i] === b[j]) { push('=', a[i]); i++; j++ }
    else if (dp[i + 1][j] >= dp[i][j + 1]) push('-', a[i++])
    else push('+', b[j++])
  }
  while (i < n) push('-', a[i++])
  while (j < m) push('+', b[j++])
  // One unchanged character between two changes reads as noise, so it joins them.
  const joined: Run[] = []
  raw.forEach((s, k) => {
    if (s.t === '=' && [...s.s].length <= 1 && k > 0 && k < raw.length - 1) joined.push({ t: '-', s: s.s }, { t: '+', s: s.s })
    else joined.push(s)
  })
  const out: Run[] = []
  let del = '', ins = ''
  const flush = () => {
    if (del) out.push({ t: '-', s: del })
    if (ins) out.push({ t: '+', s: ins })
    del = ins = ''
  }
  for (const s of joined) {
    if (s.t === '=') { flush(); out.push(s) }
    else if (s.t === '-') del += s.s
    else ins += s.s
  }
  flush()
  return out.map((s) => (s.t === '=' ? esc(s.s) : s.t === '-' ? `<del>${esc(s.s)}</del>` : `<ins>${esc(s.s)}</ins>`)).join('')
}
