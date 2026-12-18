// The type-scale journey: on each main screen, group the visible text by size, weight and color, compare headings with body text, count text under 12px and headings under the 14px body.
// SVG text is measured at its size on screen, on the star map at three zooms and on 地形, in zh-TW and en.
import { expect } from './_page.mjs'

const measure = (page) => page.evaluate(() => {
  const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && !e.closest('[inert], [aria-hidden="true"]')
  const own = (e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
  const texts = [...document.body.querySelectorAll('*')].filter((e) => !e.closest('svg') && own(e) && seen(e))
  const style = (e) => { const s = getComputedStyle(e); return { size: parseFloat(s.fontSize), weight: Number(s.fontWeight), color: s.color } }
  const key = (s) => `${s.size}px/${s.weight} ${s.color}`
  const groups = {}
  for (const e of texts) { const k = key(style(e)); groups[k] = (groups[k] ?? 0) + 1 }
  const label = (e) => `${e.tagName.toLowerCase()}${e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\s+/).join('.') : ''} "${e.textContent.trim().slice(0, 24)}"`
  const small = texts.filter((e) => style(e).size < 12).map((e) => `${style(e).size}px ${label(e)}`)
  // The CSS font-size of SVG text is in user units; the box on screen over the box in user units is every zoom and transform applied, CSS ones included.
  const vw = innerWidth, vh = innerHeight
  const svgTexts = [...document.querySelectorAll('svg text')].filter((t) => t.textContent.trim() && seen(t)).flatMap((t) => {
    const r = t.getBoundingClientRect(), b = t.getBBox()
    if (!(r.height > 0 && b.height > 0 && r.right > 0 && r.left < vw && r.bottom > 0 && r.top < vh)) return []
    const css = parseFloat(getComputedStyle(t).fontSize), m = t.getScreenCTM()
    return [{ text: `${t.textContent.trim().slice(0, 24)} (${t.getAttribute('class') ?? 'text'})`, px: Math.round(css * r.height / b.height * 100) / 100, ctm: m ? Math.round(css * Math.hypot(m.a, m.b) * 100) / 100 : null }]
  })
  const svgSmall = svgTexts.filter((x) => x.px < 11.95).map((x) => `${x.px}px svg text "${x.text}"`)
  const shownHeadings = [...document.querySelectorAll('h1, h2, h3, h4, h5, h6, [role="heading"]')].filter((e) => seen(e) && e.textContent.trim())
  const headings = shownHeadings.map((e) => `${e.tagName.toLowerCase()} ${key(style(e))} "${e.textContent.trim().slice(0, 24)}"`)
  const lowHeadings = shownHeadings.filter((e) => style(e).size < 14).map((e) => `${style(e).size}px ${label(e)}`)
  const bodyCount = {}, bodyBy = {}
  for (const e of texts.filter((x) => x.matches('p, li, td, .md p, [data-testid="v85-refined-body"] *'))) {
    const s = style(e).size
    bodyCount[s] = (bodyCount[s] ?? 0) + 1
    const kind = label(e).replace(/ ".*$/, '')
    bodyBy[s] = { ...bodyBy[s], [kind]: (bodyBy[s]?.[kind] ?? 0) + 1 }
  }
  const body = Number(Object.entries(bodyCount).sort((a, b) => b[1] - a[1])[0]?.[0] ?? 0)
  const tin = document.querySelector('#terrain.on .tin'), you = document.querySelector('#map .youl')
  const zoom = tin ? new DOMMatrix(getComputedStyle(tin).transform).a : you && seen(you) ? document.querySelector('#world').getScreenCTM().a : null
  return {
    zoom: zoom === null ? null : Math.round(zoom * 1000) / 1000,
    styles: Object.keys(groups).length,
    groups: Object.fromEntries(Object.entries(groups).sort((a, b) => b[1] - a[1])),
    body, bodyBy, headings, under12: small.length + svgSmall.length, small: [...small, ...svgSmall], lowHeadings,
    svg: { count: svgTexts.length, min: svgTexts.length ? Math.min(...svgTexts.map((x) => x.px)) : null, texts: svgTexts },
  }
})

export const TYPE_SCALE = {
  async 'type-scale'({ page, side, crumbs, goto, proof, meta, run }) {
    const found = {}
    const look = async (where, themes = true) => {
      await page.waitForTimeout(800)
      found[where] = await measure(page)
      await proof(where, { themes })
    }
    const open = async (name) => {
      await expect(async () => {
        await side.getByRole('button', { name: new RegExp(`^${name}`) }).click()
        await expect(crumbs.getByRole('button')).toHaveText(['Sai', name], { timeout: 2_000 })
      }).toPass({ timeout: 20_000 })
    }
    const openMap = async (name) => {
      await side.getByRole('button', { name: new RegExp(`^${name}`) }).click()
      await expect(page.locator('#map .youl')).toBeVisible({ timeout: 20_000 })
      await page.waitForTimeout(1_500)
    }
    const wheel = async (target, dy, times = 1) => {
      const box = await target.boundingBox()
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
      for (let i = 0; i < times; i++) { await page.mouse.wheel(0, dy); await page.waitForTimeout(800) }
      await page.waitForTimeout(1_200)
    }
    // Default, one level in, back out, then 地形 at its default, farthest and closest zoom.
    const starMap = async (p, mapName, themes) => {
      await openMap(mapName)
      await look(`${p}星圖`, themes)
      await wheel(page.locator('#map .dist:not(.you) circle').first(), -200)
      await look(`${p}星圖-放大`, themes)
      await wheel(page.locator('#map'), 200)
      await look(`${p}星圖-縮回`, themes)
      await page.locator('#mapside [data-vm="terrain"]').click()
      await expect(page.locator('#terrain.on svg')).toBeVisible({ timeout: 20_000 })
      await page.waitForTimeout(1_500)
      await look(`${p}地形`, themes)
      await wheel(page.locator('#terrain'), 300, 5)
      await look(`${p}地形-縮小`, themes)
      await wheel(page.locator('#terrain'), -300, 14)
      await look(`${p}地形-放大`, themes)
      await page.locator('#mapside [data-vm="star"]').click()
      await page.waitForTimeout(1_000)
    }
    // A smaller window fits the whole map at a smaller zoom, the farthest out the star map goes.
    const smallWindow = async (p, mapName, home, themes) => {
      await page.setViewportSize({ width: 1024, height: 700 })
      await home()
      await openMap(mapName)
      await look(`${p}星圖-縮小`, themes)
      await page.setViewportSize({ width: 1440, height: 900 })
    }

    await goto()
    await look('今天')
    await open('檔案庫')
    await expect(page.getByTestId('v85-lib-home')).toBeVisible({ timeout: 30_000 })
    await look('檔案庫')
    await page.getByTestId('v85-region-name').first().click()
    await expect(page.getByTestId('v85-lib-region-page')).toBeVisible({ timeout: 30_000 })
    await look('區域頁')
    await open('檔案庫')
    await page.getByRole('button', { name: /^行銷retention 0007 / }).click()
    await expect(page.getByRole('heading', { name: /^行銷retention 0007/, level: 1 })).toBeVisible()
    await look('來源頁')
    await page.getByRole('button', { name: '提煉', exact: true }).click()
    await page.getByRole('checkbox', { name: '我同意把上面寫的內容送給模型' }).check()
    await page.getByRole('button', { name: '送出並提煉' }).click()
    await page.getByRole('button', { name: '打開提煉稿' }).click({ timeout: 30_000 })
    await expect(page.getByTestId('v85-refined-body').getByText(/^這是第 7 份來源的第 0 段，/)).toBeVisible({ timeout: 30_000 })
    await look('提煉稿')
    await starMap('', '星圖', true)
    await open('關於你')
    await expect(page.locator('.sn-about').getByRole('button', { name: '變更紀錄' })).toBeVisible({ timeout: 20_000 })
    await look('關於你')
    await open('設定')
    await look('設定')
    await open('對話')
    await page.locator('.sn-chat-item-title').first().click()
    const thread = page.getByRole('region', { name: '對話內容' })
    await expect(thread.getByRole('paragraph').first()).toBeVisible({ timeout: 20_000 })
    await page.getByRole('textbox', { name: /問 Sai…|跟 Sai 說說…/ }).fill('MOCK 引用 行銷 設計 資料')
    await page.getByRole('button', { name: '送出' }).click()
    await expect(thread.locator('.sai-cite-summary ol').last().locator('li')).toHaveCount(2, { timeout: 30_000 })
    await expect(thread.locator('.sai-cite__mark').first()).toBeVisible()
    await expect(page.getByRole('button', { name: '送出' })).toBeVisible({ timeout: 20_000 })
    await look('對話')
    found['對話'].cite_marks = await thread.locator('.sai-cite__mark').evaluateAll((marks) => marks.map((m) => getComputedStyle(m).fontSize))
    await smallWindow('', '星圖', goto, true)

    // The star map sizes some labels from their text, so a screen can differ by locale.
    await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'en'))
    const home = async () => {
      await page.goto(`http://127.0.0.1:${run.ports.ui}/`)
      await expect(side.getByRole('button', { name: /^Star map/ })).toBeVisible({ timeout: 60_000 })
    }
    await home()
    await look('en 今天', false)
    await starMap('en ', 'Star map', false)
    await smallWindow('en ', 'Star map', home, false)

    meta({ found })
    console.log(JSON.stringify(Object.fromEntries(Object.entries(found).map(([k, f]) => [k, { zoom: f.zoom, styles: f.styles, body: f.body, under12: f.under12, svg_texts: f.svg.count, svg_min_px: f.svg.min, headings: f.headings.length, cite_marks: f.cite_marks }])), null, 1))
    const bad = Object.entries(found).flatMap(([where, f]) => [...f.small.map((x) => `${where} under 12px: ${x}`), ...f.lowHeadings.map((x) => `${where} heading under the 14px body: ${x}`)])
    if (bad.length) throw new Error(`${bad.length} text elements under 12px or headings under 14px\n${bad.slice(0, 40).join('\n')}`)
  },
}
