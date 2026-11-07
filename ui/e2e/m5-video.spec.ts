import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// M5 video page (decision G2). No real network to YouTube: the IFrame API script and the
// nocookie player are stubbed, and so is the transcript. Highlight writes are stubbed too,
// so this runs against a runtime with or without the M5 capture routes.

// A fresh 11-char id per run: highlights saved by earlier runs on a shared id would sit on the same timeline.
const VID = ('t' + Date.now().toString(36) + 'xxxxxxxxxx').slice(0, 11)
const LINES = [
  { t: 0, text: 'Welcome back to the show.' },
  { t: 30, text: 'Today we talk about memory.' },
  { t: 90, text: 'The key idea is that spaced repetition beats cramming.' },
  { t: 120, text: 'The second idea is retrieval practice.' },
  { t: 150, text: 'Thanks for listening.' },
]

// A stand-in for the official API: same constructor and methods Sai uses, plus fire() for tests.
const YT_STUB = `(() => {
  class Player {
    constructor(el, opts) {
      this.opts = opts; this.t = Number(opts.playerVars.start || 0)
      const f = document.createElement('iframe'); f.src = opts.host + '/embed/' + opts.videoId; f.title = 'stub player'
      el.replaceWith(f); this.f = f; window.__yt = this
      setTimeout(() => opts.events.onReady({ data: null, target: this }), 0)
    }
    getCurrentTime() { return this.t }
    getDuration() { return 600 }
    getPlayerState() { return 1 }
    seekTo(s) { this.t = s }
    destroy() { this.f.remove() }
    fire(name, data) { this.opts.events[name]({ data, target: this }) }
  }
  window.YT = { Player }
  window.onYouTubeIframeAPIReady && window.onYouTubeIframeAPIReady()
})()`

async function openVideo(page: Page, transcript: 'stub' | 'none' = 'stub') {
  await skipFirstRun(page)
  await page.addInitScript(() => {
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv'))
  })
  // Anything else on a YouTube host would be real network: refuse it. (A later route wins, so the stubs below take precedence.)
  await page.route(/youtube(-nocookie)?\.com|ytimg\.com|googlevideo\.com/, (r) => r.abort())
  await page.route('https://www.youtube.com/iframe_api', (r) => r.fulfill({ contentType: 'text/javascript', body: YT_STUB }))
  await page.route('https://www.youtube-nocookie.com/**', (r) => r.fulfill({ contentType: 'text/html', body: '<html><body>stub player</body></html>' }))
  await page.route(`**/v1/capture/transcripts/${VID}`, (r) => r.fulfill(transcript === 'stub'
    ? { json: { ok: true, transcript: { video_id: VID, title: 'Memory, explained', channel: 'Test channel', lines: LINES } } }
    : { status: 404, json: { ok: false, error: 'not_found' } }))
  await page.goto(`/?video=${VID}&t=96`)
}

const yt = (page: Page) => ({
  time: () => page.evaluate(() => (window as unknown as { __yt: { t: number } }).__yt.t),
  play: (t: number) => page.evaluate((s) => { const p = (window as unknown as { __yt: { t: number; fire: (n: string, d: number) => void } }).__yt; p.t = s; p.fire('onStateChange', 1) }, t),
  fire: (name: string, data: number) => page.evaluate(([n, d]) => (window as unknown as { __yt: { fire: (n: string, d: number) => void } }).__yt.fire(n as string, d as number), [name, data] as const),
})

test('the video page embeds the nocookie player and follows playback in the transcript', async ({ page }) => {
  await openVideo(page)
  await expect(page.getByRole('region', { name: 'Video player' }).locator('iframe')).toHaveAttribute('src', `https://www.youtube-nocookie.com/embed/${VID}`)
  await expect(page.getByRole('heading', { name: 'Memory, explained' })).toBeVisible()

  // t=96 → the line that started at 1:30 is current.
  const now = page.locator('.x-line[aria-current="time"]')
  await expect(now).toContainText('spaced repetition')

  // Playing: Sai reads the player time about four times a second.
  await yt(page).play(125)
  await expect(now).toContainText('retrieval practice')

  // A timestamp seeks the player.
  await page.getByRole('button', { name: 'Play from 2:30' }).click()
  expect(await yt(page).time()).toBe(150)
  await expect(now).toContainText('Thanks for listening')
})

test('a transcript selection is saved as a video highlight and pinned on the timeline', async ({ page }) => {
  let posted: { anchor?: Record<string, unknown>; quote?: string } | null = null
  await page.route('**/v1/highlights**', async (r) => {
    const req = r.request()
    if (req.method() !== 'POST') return r.continue()
    if (req.url().includes('/suggest')) return r.fulfill({ json: { ok: true, filing: null, links: [] } })
    posted = req.postDataJSON()
    const now = new Date().toISOString()
    return r.fulfill({ status: 201, json: { ok: true, excerpt: {
      id: 'exc_e2e000000001', quote: posted!.quote, note: 'e2e note', intent: 'INSIGHT', anchor: posted!.anchor, quote_origin: 'TRANSCRIPT',
      source_state: 'AVAILABLE', filing: { concept_ref: null, status: null, origin: null }, links: [], created_at: now, updated_at: now, revision: 1, status: 'ACTIVE',
    } } })
  })
  await openVideo(page)

  const quote = 'spaced repetition beats cramming'
  const line = page.locator('.x-line').filter({ hasText: quote }).locator('[data-tx]')
  await line.evaluate((el, q) => {
    const n = el.firstChild as Text
    const at = n.data.indexOf(q)
    const r = document.createRange()
    r.setStart(n, at)
    r.setEnd(n, at + q.length)
    window.getSelection()!.removeAllRanges()
    window.getSelection()!.addRange(r)
  }, quote)
  await line.dispatchEvent('mouseup')
  await page.getByRole('button', { name: 'Highlight', exact: true }).click()
  const sticky = page.getByRole('dialog', { name: 'New highlight' })
  await sticky.getByRole('textbox', { name: 'Your note' }).fill('e2e note')
  await sticky.getByRole('button', { name: 'Save to Knowledge' }).click()
  await expect(page.getByRole('status').filter({ hasText: '+1 highlight' })).toBeVisible({ timeout: 10_000 })

  expect(posted!.quote).toBe(quote)
  expect(posted!.anchor).toMatchObject({ kind: 'video', source_ref: `youtube:${VID}`, t_start: 90, t_end: 120 })
  expect(String(posted!.anchor!.quote_hash)).toMatch(/^[0-9a-f]{64}$/)

  // The mark is drawn on the line, and a pin on the timeline seeks to it.
  expect(await page.evaluate(() => CSS.highlights.get('sai-hl')?.size ?? 0)).toBe(1)
  await page.getByRole('button', { name: /^Play your highlight at 1:30/ }).click()
  expect(await yt(page).time()).toBe(90)
})

test('a video that refuses embedding says so and links to YouTube; no transcript is said honestly', async ({ page }) => {
  await openVideo(page, 'none')
  await expect(page.getByText('No transcript yet')).toBeVisible()
  await expect(page.locator('.x-line')).toHaveCount(0)

  await expect(page.getByRole('region', { name: 'Video player' }).locator('iframe')).toBeAttached()
  await yt(page).fire('onError', 150)
  const alert = page.getByRole('alert')
  await expect(alert).toContainText("This video can't be played inside Sai")
  await expect(alert.getByRole('link')).toHaveAttribute('href', `https://www.youtube.com/watch?v=${VID}&t=96s`)
})
