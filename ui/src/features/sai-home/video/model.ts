import type { Excerpt } from '../../../lib/runtimeApi'
import { collapseWs } from '../highlight/anchor'

export const isVideoId = (id: string | null | undefined): id is string => typeof id === 'string' && /^[A-Za-z0-9_-]{11}$/.test(id)

export function fmtTime(seconds: number): string {
  const s = Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), r = s % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`
}

export const youtubeWatchUrl = (id: string, t = 0) => `https://www.youtube.com/watch?v=${encodeURIComponent(id)}&t=${Math.max(0, Math.floor(t))}s`

export const isHttpUrl = (url: string) => /^https?:\/\//i.test(url)

export function webDomain(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, '') } catch { return '' }
}

// Text Fragments syntax characters must be escaped too; encodeURIComponent leaves '-' alone.
const enc = (s: string) => encodeURIComponent(s).replace(/-/g, '%2D')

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
