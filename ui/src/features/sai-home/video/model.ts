import type { Excerpt, TranscriptLine } from '../../../lib/runtimeApi'
import { collapseWs } from '../highlight/anchor'
import { HOME_NEXT_PATH } from '../paths'

/** A YouTube video id: 11 characters of [A-Za-z0-9_-]. */
export const isVideoId = (id: string | null | undefined): id is string => typeof id === 'string' && /^[A-Za-z0-9_-]{11}$/.test(id)

/** 96 → "1:36", 3725 → "1:02:05". Negative or not a number → "0:00". */
export function fmtTime(seconds: number): string {
  const s = Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`
}

/** The `t` of a link: "96", "96.5", "96s", "1:36", "1m36s", "1h2m5s". Anything else → 0. */
export function parseT(raw: string | null | undefined): number {
  const v = (raw ?? '').trim()
  if (/^\d+(\.\d+)?s?$/.test(v)) return parseFloat(v)
  if (/^\d+(:\d{1,2}){1,2}$/.test(v)) return v.split(':').reduce((acc, p) => acc * 60 + Number(p), 0)
  const hms = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(v)
  if (v && hms) return Number(hms[1] ?? 0) * 3600 + Number(hms[2] ?? 0) * 60 + Number(hms[3] ?? 0)
  return 0
}

/** Index of the line being spoken at `time`: the last line that starts at or before it (lines sorted by t). */
export function currentLineIndex(lines: TranscriptLine[], time: number): number {
  let lo = 0, hi = lines.length - 1, at = lines.length ? 0 : -1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (lines[mid].t <= time) { at = mid; lo = mid + 1 } else hi = mid - 1
  }
  return at
}

/** The deep link that opens a video in Sai at a second. */
export const videoHref = (id: string, t = 0) => `${HOME_NEXT_PATH}?video=${encodeURIComponent(id)}&t=${Math.max(0, Math.floor(t))}`

export const youtubeWatchUrl = (id: string, t = 0) => `https://www.youtube.com/watch?v=${encodeURIComponent(id)}&t=${Math.max(0, Math.floor(t))}s`

export const isHttpUrl = (url: string) => /^https?:\/\//i.test(url)

/** "www.example.com" → "example.com"; not a URL → ''. */
export function webDomain(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, '') } catch { return '' }
}

// Text Fragments syntax characters must be escaped too; encodeURIComponent leaves '-' alone.
const enc = (s: string) => encodeURIComponent(s).replace(/-/g, '%2D')

/**
 * "Open at source" for a web highlight: url#:~:text=<exact>. A long quote uses
 * the textStart,textEnd form (first and last words), which browsers match more
 * reliably than one long string. Any existing fragment is replaced.
 */
export function textFragmentUrl(url: string, exact: string): string {
  const base = url.split('#')[0]
  const words = collapseWs(exact).split(' ').filter(Boolean)
  if (!words.length) return base
  const text = words.length > 12 ? `${enc(words.slice(0, 5).join(' '))},${enc(words.slice(-5).join(' '))}` : enc(words.join(' '))
  return `${base}#:~:text=${text}`
}

export type ExcerptSource =
  | { kind: 'chat'; threadId: string; messageId: string }
  | { kind: 'video'; videoId: string; t: number }
  | { kind: 'web'; url: string; exact: string; domain: string }

/** Where one highlight came from, read from its anchor; null for an anchor this page cannot open. */
export function excerptSource(ex: Pick<Excerpt, 'anchor' | 'quote'>): ExcerptSource | null {
  const a = ex.anchor
  if (!a) return null
  if (a.kind === 'chat') return a.thread_id && a.message_id ? { kind: 'chat', threadId: a.thread_id, messageId: a.message_id } : null
  if (a.kind === 'video') {
    const id = /^youtube:(.+)$/.exec(a.source_ref ?? '')?.[1]
    return isVideoId(id) ? { kind: 'video', videoId: id, t: Math.max(0, Number(a.t_start) || 0) } : null
  }
  if (a.kind === 'web') return isHttpUrl(a.url ?? '') ? { kind: 'web', url: a.url, exact: a.exact || ex.quote, domain: webDomain(a.url) } : null
  return null
}

/** The person's highlights of one video, earliest first. */
export const videoHighlights = (items: Excerpt[], videoId: string) =>
  items
    .filter((e) => e.anchor?.kind === 'video' && e.anchor.source_ref === `youtube:${videoId}`)
    .sort((a, b) => (a.anchor as { t_start: number }).t_start - (b.anchor as { t_start: number }).t_start)

/** The page title: the transcript's title, else the player's, else the generic fallback. */
export function videoTitle(transcriptTitle: string | null | undefined, playerTitle: string | null | undefined, fallback: string): string {
  return transcriptTitle?.trim() || playerTitle?.trim() || fallback
}
