import { isVideoId } from '../video/model'

/** What the Home composer offers for a link typed on its own (VIDEO-URL-ENTRY): the video page, or reading the page into Sources. */
export type LinkChip = { kind: 'video'; id: string } | { kind: 'web'; url: string }

const YT_HOSTS = new Set(['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be'])

/** The YouTube video id of a watch, shorts, live, embed or youtu.be link; null for anything else. */
export function youtubeId(url: URL): string | null {
  if (!YT_HOSTS.has(url.hostname.toLowerCase())) return null
  const parts = url.pathname.split('/').filter(Boolean)
  const id = url.hostname.toLowerCase() === 'youtu.be' ? parts[0]
    : parts[0] === 'watch' ? url.searchParams.get('v')
    : ['shorts', 'live', 'embed', 'v'].includes(parts[0]) ? parts[1]
    : null
  return isVideoId(id) ? id : null
}

/** A chip only when the whole text is one http(s) link: words around a link are a question, sent as typed. */
export function linkChip(text: string): LinkChip | null {
  const raw = text.trim()
  if (/\s/.test(raw) || !/^https?:\/\//i.test(raw)) return null
  let url: URL
  try { url = new URL(raw) } catch { return null }
  const id = youtubeId(url)
  return id ? { kind: 'video', id } : { kind: 'web', url: raw }
}
