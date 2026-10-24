import { expect, it } from 'vitest'
import { linkChip } from './composerLinks'

it('offers the video page for a YouTube link in any of its shapes', () => {
  for (const url of [
    'https://www.youtube.com/watch?v=jNQXAC9IVRw&t=12s',
    'https://youtu.be/jNQXAC9IVRw?si=abc',
    'https://m.youtube.com/shorts/jNQXAC9IVRw',
    'https://www.youtube.com/live/jNQXAC9IVRw',
  ]) expect(linkChip(` ${url} `)).toEqual({ kind: 'video', id: 'jNQXAC9IVRw' })
})

it('offers reading any other http(s) page; a bad video id reads as a page', () => {
  expect(linkChip('https://example.com/post?a=1')).toEqual({ kind: 'web', url: 'https://example.com/post?a=1' })
  expect(linkChip('https://www.youtube.com/watch?v=short')).toEqual({ kind: 'web', url: 'https://www.youtube.com/watch?v=short' })
  expect(linkChip('https://www.youtube.com/@channel')).toEqual({ kind: 'web', url: 'https://www.youtube.com/@channel' })
})

it('offers nothing for a question, words around a link, or a non-http link', () => {
  expect(linkChip('what is https://example.com about?')).toBeNull()
  expect(linkChip('看這個 https://youtu.be/jNQXAC9IVRw')).toBeNull()
  expect(linkChip('ftp://example.com/file')).toBeNull()
  expect(linkChip('example.com')).toBeNull()
  expect(linkChip('')).toBeNull()
})
