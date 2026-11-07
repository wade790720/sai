import { describe, expect, it } from 'vitest'
import type { Excerpt } from '../../../lib/runtimeApi'
import { currentLineIndex, excerptSource, fmtTime, isVideoId, parseT, textFragmentUrl, videoHighlights, videoHref, videoTitle, youtubeWatchUrl } from './model'

describe('time', () => {
  it('formats seconds', () => {
    expect(fmtTime(0)).toBe('0:00')
    expect(fmtTime(96)).toBe('1:36')
    expect(fmtTime(96.9)).toBe('1:36')
    expect(fmtTime(3725)).toBe('1:02:05')
    expect(fmtTime(-3)).toBe('0:00')
    expect(fmtTime(NaN)).toBe('0:00')
  })
  it('parses the t of a link', () => {
    expect(parseT('96')).toBe(96)
    expect(parseT('96.5')).toBe(96.5)
    expect(parseT('96s')).toBe(96)
    expect(parseT('1:36')).toBe(96)
    expect(parseT('1:02:05')).toBe(3725)
    expect(parseT('1m36s')).toBe(96)
    expect(parseT('1h2m5s')).toBe(3725)
    expect(parseT(null)).toBe(0)
    expect(parseT('')).toBe(0)
    expect(parseT('-4')).toBe(0)
    expect(parseT('abc')).toBe(0)
  })
})

describe('current line', () => {
  const lines = [{ t: 0, text: 'a' }, { t: 10, text: 'b' }, { t: 95, text: 'c' }, { t: 120, text: 'd' }]
  it('is the last line that started', () => {
    expect(currentLineIndex(lines, 0)).toBe(0)
    expect(currentLineIndex(lines, 9.9)).toBe(0)
    expect(currentLineIndex(lines, 10)).toBe(1)
    expect(currentLineIndex(lines, 96)).toBe(2)
    expect(currentLineIndex(lines, 9999)).toBe(3)
  })
  it('before the first line is the first line; no lines is -1', () => {
    expect(currentLineIndex([{ t: 5, text: 'x' }], 1)).toBe(0)
    expect(currentLineIndex([], 3)).toBe(-1)
  })
})

describe('Text Fragment URL', () => {
  it('encodes the quote, including the fragment syntax characters', () => {
    expect(textFragmentUrl('https://ex.com/a', 'cats & dogs, well-fed')).toBe('https://ex.com/a#:~:text=cats%20%26%20dogs%2C%20well%2Dfed')
    expect(textFragmentUrl('https://ex.com/a', '中文 引用')).toBe(`https://ex.com/a#:~:text=${encodeURIComponent('中文 引用')}`)
  })
  it('collapses whitespace and replaces an existing fragment', () => {
    expect(textFragmentUrl('https://ex.com/a#top', ' one\n two ')).toBe('https://ex.com/a#:~:text=one%20two')
  })
  it('uses start,end for a long quote', () => {
    const long = Array.from({ length: 40 }, (_, i) => `w${i}`).join(' ')
    expect(textFragmentUrl('https://ex.com/', long)).toBe('https://ex.com/#:~:text=w0%20w1%20w2%20w3%20w4,w35%20w36%20w37%20w38%20w39')
  })
})

describe('anchors', () => {
  const ex = (anchor: unknown, quote = 'q') => ({ anchor, quote }) as Pick<Excerpt, 'anchor' | 'quote'>
  it('maps a video anchor to an in-Sai link', () => {
    expect(excerptSource(ex({ kind: 'video', source_ref: 'youtube:dQw4w9WgXcQ', t_start: 96.4, quote_hash: 'h' }))).toEqual({ kind: 'video', videoId: 'dQw4w9WgXcQ', t: 96.4 })
    expect(videoHref('dQw4w9WgXcQ', 96.4)).toBe('/?video=dQw4w9WgXcQ&t=96')
    expect(youtubeWatchUrl('dQw4w9WgXcQ', 96)).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=96s')
  })
  it('refuses a bad video ref and a non-http web url', () => {
    expect(excerptSource(ex({ kind: 'video', source_ref: 'vimeo:123', t_start: 1 }))).toBeNull()
    expect(excerptSource(ex({ kind: 'video', source_ref: 'youtube:short', t_start: 1 }))).toBeNull()
    expect(excerptSource(ex({ kind: 'web', url: 'javascript:alert(1)', exact: 'x' }))).toBeNull()
  })
  it('maps web and chat anchors', () => {
    expect(excerptSource(ex({ kind: 'web', url: 'https://www.ex.com/p', exact: 'hello' }))).toEqual({ kind: 'web', url: 'https://www.ex.com/p', exact: 'hello', domain: 'ex.com' })
    expect(excerptSource(ex({ kind: 'chat', thread_id: 't', message_id: 'm', start: 0, end: 1 }))).toEqual({ kind: 'chat', threadId: 't', messageId: 'm' })
  })
  it('picks the highlights of one video, earliest first', () => {
    const mk = (id: string, ref: string, t: number) => ({ id, anchor: { kind: 'video', source_ref: ref, t_start: t } }) as unknown as Excerpt
    const items = [mk('a', 'youtube:dQw4w9WgXcQ', 50), mk('b', 'youtube:xxxxxxxxxxx', 1), mk('c', 'youtube:dQw4w9WgXcQ', 5)]
    expect(videoHighlights(items, 'dQw4w9WgXcQ').map((e) => e.id)).toEqual(['c', 'a'])
    expect(isVideoId('dQw4w9WgXcQ')).toBe(true)
    expect(isVideoId('dQw4w9WgXc')).toBe(false)
  })
})

describe('video title', () => {
  it('uses the transcript title first', () => {
    expect(videoTitle('From transcript', 'From player', 'YouTube video')).toBe('From transcript')
  })
  it('uses the player title when there is no transcript', () => {
    expect(videoTitle(undefined, 'From player', 'YouTube video')).toBe('From player')
    expect(videoTitle('  ', 'From player', 'YouTube video')).toBe('From player')
  })
  it('falls back to the generic title only when neither is known', () => {
    expect(videoTitle(null, '', 'YouTube video')).toBe('YouTube video')
  })
})
