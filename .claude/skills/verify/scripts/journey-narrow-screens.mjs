// The narrow-screens journey: 今天, 對話, 檔案庫, 星圖 and a source page at 1440×900, 1024×768 and 375×812 (a touch phone).
// On each it lists the elements whose right edge passes the window, the main column width, the page title's line count,
// the chat list's thread names, the star map's side panel, the elements at the right edge near y=590, the controls the composer or the zoom buttons cover with the page scrolled to its end,
// breadcrumbs under the top-right buttons, a cut 檔案庫 breadcrumb, region-row items on too many lines, and star-map regions outside the map. The star map is also measured after the window narrows under it.
// At 1024 and 375 the chat list is driven by keyboard and by touch: focus in and back out, a tap outside, its close button, and the toggle at the end of a long conversation.
import fs from 'node:fs'
import path from 'node:path'
import { expect } from './_page.mjs'

export const measure = async (page) => {
  // A page scrolled to its end shows whether its last controls can come out from under the composer and the zoom buttons.
  await page.evaluate(() => {
    for (const e of document.querySelectorAll('#stage *')) if (e.scrollHeight > e.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(e).overflowY)) e.scrollTop = e.scrollHeight
  })
  await page.waitForTimeout(300)
  const found = await page.evaluate(() => {
    const vw = innerWidth
    const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && !e.closest('[inert], [aria-hidden="true"]')
    const label = (e) => `${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}${typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).join('.') : ''}`
    // An element inside a box that clips sideways is cut there, not past the window.
    const clipped = (e) => {
      for (let p = e.parentElement; p; p = p.parentElement) {
        if (getComputedStyle(p).overflowX !== 'visible' && p.getBoundingClientRect().right <= vw + 0.5) return true
      }
      return false
    }
    const over = [...document.body.querySelectorAll('*')].filter((e) => {
      const r = e.getBoundingClientRect()
      return r.width > 0 && r.height > 0 && r.right > vw + 0.5 && seen(e) && !clipped(e)
    }).map((e) => `${label(e)} right=${Math.round(e.getBoundingClientRect().right)}`)
    const h1 = [...document.querySelectorAll('h1')].find((e) => seen(e) && e.textContent.trim())
    const lines = h1 ? Math.round(h1.getBoundingClientRect().height / parseFloat(getComputedStyle(h1).lineHeight)) : null
    const column = ['.sn-chat-main', '#doc', '#tdoc'].map((s) => document.querySelector(s)).find((e) => e && seen(e))
    const names = [...document.querySelectorAll('.sn-chat-item-name')].filter(seen).map((e) => e.getBoundingClientRect().width)
    const side = document.querySelector('#mapside')
    const chat = document.querySelector('.sn-chat')
    const chatMain = document.querySelector('.sn-chat-main')
    const edge = [...new Set([570, 590, 610].flatMap((y) => document.elementsFromPoint(vw - 3, y)).filter((e) => e !== document.documentElement && e !== document.body).map(label))].slice(0, 8)
    const overlays = [...document.querySelectorAll('#composer .cbox, .sai-composer, #zoom')].filter(seen)
    const covered = [...document.querySelectorAll('button, a[href], input, select')].filter((b) => seen(b) && !overlays.some((o) => o.contains(b)) && !b.closest('#side, #top')).filter((b) => {
      const r = b.getBoundingClientRect()
      if (!(r.width > 0 && r.height > 0 && r.top < innerHeight && r.bottom > 0)) return false
      const top = document.elementFromPoint(r.left + r.width / 2, Math.min(r.top + r.height / 2, innerHeight - 1))
      return top && overlays.some((o) => o.contains(top))
    }).map((b) => `${label(b)} "${(b.textContent || b.getAttribute('aria-label') || '').trim().slice(0, 16)}"`)
    const tools = document.querySelector('#top .tools')?.getBoundingClientRect()
    // Lines an item shows: the distinct tops of its line boxes. A region name is clamped, so its hidden lines still have
    // boxes; it counts its visible height in lines instead.
    const linesOf = (e) => {
      const b = e.matches('[data-testid="v85-region-name"]') && e.querySelector('b')
      if (b) return Math.round(b.getBoundingClientRect().height / parseFloat(getComputedStyle(b).lineHeight))
      const r = document.createRange()
      r.selectNodeContents(e)
      return new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size
    }
    const region = [...document.querySelectorAll('[data-testid="v85-lib-region"] .ldh, [data-testid="v85-lib-unplaced"] .ldh')].filter(seen).flatMap((h) => [
      ['name', h.querySelector('[data-testid="v85-region-name"]'), 2], ['count', h.querySelector('.n'), 1],
      ['essence', h.querySelector('[data-testid="v85-essence-tag"]'), 1], ['map link', h.querySelector('[data-go^="district:"]'), 1],
      ['reorg link', h.querySelector('[data-testid="v85-lib-reorg-open"]'), 1],
    ].filter(([, e, most]) => e && linesOf(e) > most).map(([what, e]) => `${what} "${e.textContent.trim().slice(0, 16)}" on ${linesOf(e)} lines`))
    const here = document.querySelector('#ladder .v84crumb.current span')
    const crumbsOver = tools ? [...document.querySelectorAll('#ladder > *')].filter((e) => seen(e) && e.getBoundingClientRect().right > tools.left + 0.5).map(label) : []
    const map = document.querySelector('#map')
    const m = map && seen(map) ? map.getBoundingClientRect() : null
    const mapOut = m ? [...document.querySelectorAll('#map .dist:not(.hidden) .body, #map .neb:not(.hidden) .nring')].filter((e) => {
      const r = e.getBoundingClientRect()
      return r.width > 0 && (r.left < m.left - 0.5 || r.right > m.right + 0.5 || r.top < m.top - 0.5 || r.bottom > m.bottom + 0.5)
    }).map((e) => `${label(e.parentElement)} ${label(e)}`) : []
    return {
      vw, scroll_width: document.documentElement.scrollWidth, over, title: h1?.textContent.trim().slice(0, 30) ?? null, title_lines: lines,
      column: column ? Math.round(column.getBoundingClientRect().width) : null,
      thread_name: names.length ? Math.round(Math.min(...names)) : null, map_side: side && seen(side) ? Math.round(side.getBoundingClientRect().width) : null,
      chat_short: chatMain && seen(chatMain) ? Math.round(chat.getBoundingClientRect().height - chatMain.getBoundingClientRect().height) : 0, edge, covered, map_out: mapOut, crumbs_over: crumbsOver, region,
      crumb: here ? { text: here.textContent, cut: here.scrollWidth > here.clientWidth } : null,
      kbd_visible: [...document.querySelectorAll('kbd')].filter(seen).length,
      help_entry: [...document.querySelectorAll('#bHelp')].filter(seen).length,
    }
  })
  await page.evaluate(() => { for (const e of document.querySelectorAll('#stage *')) if (e.scrollTop) e.scrollTop = 0 })
  return found
}

const SIZES = [
  { name: '1440', width: 1440, height: 900 },
  { name: '1024', width: 1024, height: 768 },
  { name: '375', width: 375, height: 812, mobile: true },
]

export const NARROW_SCREENS = {
  async 'narrow-screens'({ page, run, meta, proof, out, api }) {
    const found = {}
    const scrolled = {}
    const concept = (await api('/v1/universe')).body.candidates.find((c) => c.kind === 'CONCEPT')
    const browser = page.context().browser()
    for (const size of SIZES) {
      const context = size.mobile
        ? await browser.newContext({ viewport: { width: size.width, height: size.height }, hasTouch: true, isMobile: true, locale: 'zh-TW', timezoneId: 'Asia/Taipei' })
        : page.context()
      const p = size.mobile ? await context.newPage() : page
      if (size.mobile) {
        await p.route('**/v1/first-run', (route) => route.request().method() === 'GET'
          ? route.fulfill({ json: { ok: true, tenant_id: 'verify', done: true, empty: false, needed: false }, headers: { 'access-control-allow-origin': '*' } })
          : route.continue())
        await p.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
      } else {
        await p.setViewportSize({ width: size.width, height: size.height })
      }
      const crumbs = p.getByRole('navigation', { name: '目前位置與導覽路徑' })
      const side = p.getByRole('complementary').first().getByRole('navigation')
      const proofOf = async (where) => {
        if (!size.mobile) return proof(`${size.name}-${where}`)
        const base = path.join(out, `${size.name}-${where}`)
        fs.writeFileSync(`${base}.aria.txt`, await p.locator('body').ariaSnapshot(), 'utf8')
        await p.screenshot({ path: `${base}.png`, animations: 'disabled', caret: 'hide' })
      }
      const look = async (where) => {
        await p.waitForTimeout(900)
        found[`${size.name} ${where}`] = await measure(p)
        await proofOf(where)
      }
      // Opening a page by its sidebar button's accessible name fails when a narrow window hides the label from it.
      const open = async (name) => {
        await expect(async () => {
          await side.getByRole('button', { name: new RegExp(`^${name}`) }).click()
          await expect(crumbs.getByRole('button').last()).toHaveText(name, { timeout: 2_000 })
        }).toPass({ timeout: 20_000 })
      }
      await p.goto(`http://127.0.0.1:${run.ports.ui}/`)
      await expect(crumbs.getByRole('button').last()).toHaveText('今天', { timeout: 120_000 })
      await look('今天')
      if (size.mobile) {
        await p.getByRole('button', { name: '顏色規則、設定、鍵盤（?）' }).click()
        const help = p.getByRole('dialog', { name: /./ }).filter({ has: p.locator('.ckey') })
        await expect(help).toBeVisible()
        const box = await help.boundingBox()
        found[`${size.name} 說明面板`] = { help_box: box, help_inside: box.x >= 0 && box.x + box.width <= size.width + 0.5, keyboard_section: await p.locator('#help .keys').isVisible() }
        await look('說明')
        // The help closes on a tap outside its box.
        await p.mouse.click(4, size.height - 4)
        await expect(help).toBeHidden()
      }
      await open('檔案庫')
      await expect(p.getByTestId('v85-lib-home')).toBeVisible({ timeout: 30_000 })
      await look('檔案庫')
      await p.getByRole('button', { name: /^行銷retention 0007 / }).click()
      await expect(p.getByRole('heading', { name: /^行銷retention 0007/, level: 1 })).toBeVisible()
      await look('來源頁')
      await open('對話')
      await expect(p.locator('.sn-chat-main')).toBeVisible({ timeout: 20_000 })
      await look('對話')
      // Under 1120px the chat list opens over the conversation from 對話列表, and picking a thread closes it.
      const list = p.getByRole('complementary', { name: '對話', exact: true })
      if (size.width <= 1120) {
        await expect(list).toBeHidden()
        await p.getByRole('button', { name: '對話列表', expanded: false }).click()
        await expect(list).toBeVisible()
        await look('對話-列表')
        // A pointer or touch pick leaves the composer alone, so a phone raises no keyboard over the picked conversation.
        const pick = list.getByRole('button', { name: /^關於/ }).first()
        await (size.mobile ? pick.tap() : pick.click())
        await expect(list).toBeHidden()
        const toggle = p.getByRole('button', { name: '對話列表', exact: true })
        await expect(toggle).toHaveAttribute('aria-expanded', 'false')
        await expect(toggle).toBeFocused()
        // Keyboard: Enter on 對話列表 moves the focus into the list, Escape closes it and gives the focus back to the toggle.
        const inList = () => list.evaluate((e) => e.contains(document.activeElement))
        await toggle.focus()
        await p.keyboard.press('Enter')
        await expect(list).toBeVisible()
        await expect.poll(inList, { timeout: 2_000, message: `${size.name} focus moves into the opened chat list` }).toBe(true)
        await p.keyboard.press('Escape')
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        // Saving a rename with Enter puts the focus on that row's "…" and opens no menu; one Escape then closes the list.
        await p.keyboard.press('Enter')
        await expect(list).toBeVisible()
        const tid = await list.locator('.sn-chat-item').first().getAttribute('data-thread')
        const more = list.locator(`.sn-chat-item[data-thread="${tid}"] [aria-haspopup="menu"]`)
        await (size.mobile ? more.tap() : more.click())
        await p.getByRole('menuitem', { name: '重新命名' }).click()
        // A new title each run, so the rename really saves and the list reloads under the focus.
        const renamed = `改名 ${size.name} ${Date.now()}`
        await list.getByRole('textbox', { name: '重新命名' }).fill(renamed)
        await p.keyboard.press('Enter')
        // Read at once: a menu opened by mistake was closed again within 50ms by the list reload after the save.
        const opened = await p.getByRole('menu').count()
        if (opened) throw new Error(`${size.name} saving a rename with Enter opens the row menu`)
        await expect(list.locator(`.sn-chat-item[data-thread="${tid}"] .sn-chat-item-name`)).toHaveText(renamed)
        await p.waitForTimeout(300)
        await expect(p.getByRole('menu')).toHaveCount(0)
        await expect(more).toBeFocused()
        await p.keyboard.press('Escape')
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        // Enter on a thread closes the list and moves the focus to the composer. 1m's thread 20 has a 3000-character answer.
        await p.keyboard.press('Enter')
        await expect.poll(inList, { timeout: 2_000 }).toBe(true)
        await list.getByRole('button', { name: /^關於.+的討論 20(?!\d)/ }).focus()
        await p.keyboard.press('Enter')
        await expect(list).toBeHidden()
        await expect(p.getByRole('textbox', { name: '問 Sai…' })).toBeFocused()
        // At the end of a long conversation the toggle is still on screen and on top.
        await p.waitForTimeout(900)
        const rest = await p.locator('.sn-chat-scroll').evaluate((e) => { e.scrollTop = e.scrollHeight; return e.scrollHeight - e.clientHeight })
        if (rest < 200) throw new Error(`${size.name} thread 20 is not longer than the window (${rest}px to scroll)`)
        await p.waitForTimeout(300)
        const reach = await toggle.evaluate((b) => {
          const r = b.getBoundingClientRect()
          return r.top >= 0 && r.bottom <= innerHeight && b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))
        })
        scrolled[size.name] = { scrolled: rest, toggle_reachable: reach }
        await proofOf('對話-捲到底')
        // The sticky header shows the panel's glow through it, in both themes.
        await p.locator('#bTheme').click()
        await p.waitForTimeout(400)
        await proofOf('對話-捲到底-另一主題')
        await p.locator('#bTheme').click()
        if (!reach) throw new Error(`${size.name} 對話列表 is off screen after scrolling a long conversation to its end`)
        // A tap outside the list closes it; so does the list's own close button, which the 375 list keeps over the toggle.
        await toggle.click()
        await expect(list).toBeVisible()
        const box = await list.boundingBox()
        const outside = [box.x + box.width + 12, box.y + box.height / 2]
        await (size.mobile ? p.touchscreen.tap(...outside) : p.mouse.click(...outside))
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        await toggle.click()
        await list.getByRole('button', { name: '關閉對話列表' }).click()
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        // Left open, the list does not come back over the conversation after the window widens past 1120 and narrows again.
        if (!size.mobile) {
          await toggle.click()
          await p.setViewportSize({ width: 1440, height: 900 })
          await expect(list).toBeVisible()
          await p.setViewportSize({ width: size.width, height: size.height })
          await expect(list).toBeHidden()
        }
      } else {
        await expect(list).toBeVisible()
      }
      await open('星圖')
      await expect(p.locator('#map .youl')).toBeVisible({ timeout: 20_000 })
      await p.waitForTimeout(1_500)
      await look('星圖')
      if (size.name === '1440') {
        await p.setViewportSize({ width: 1024, height: 768 })
        await p.waitForTimeout(1_500)
        await look('星圖-視窗縮窄後')
        await p.setViewportSize({ width: size.width, height: size.height })
      }
      await p.goto(`http://127.0.0.1:${run.ports.ui}/?go=${encodeURIComponent(`concept:${concept.id}`)}`)
      await expect(p.locator('#tdoc h1')).toBeVisible({ timeout: 30_000 })
      await look('概念頁')
      if (size.mobile) await context.close()
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    meta({ found, scrolled })
    console.log(JSON.stringify({ found, scrolled }, null, 1))
    const bad = Object.entries(found).flatMap(([where, f]) => 'help_box' in f ? [
      ...(f.help_inside ? [] : [`${where} help runs past the window: ${JSON.stringify(f.help_box)}`]),
      ...(f.keyboard_section ? [`${where} help shows keyboard keys on a touch phone`] : []),
    ] : [
      ...f.over.map((x) => `${where} past the right edge: ${x}`),
      ...(f.scroll_width > f.vw ? [`${where} page scrolls sideways: ${f.scroll_width} > ${f.vw}`] : []),
      ...(f.title_lines > 1 && !where.startsWith('375') ? [`${where} title on ${f.title_lines} lines: ${f.title}`] : []),
      ...(where.startsWith('1024') && !where.includes('星圖') && !(f.column >= 560) ? [`${where} main column ${f.column}px`] : []),
      // 星圖 has no reading column. Its text sits in the side panel, so at 1024 the panel keeps its width, and map_out checks the map itself.
      ...(where.startsWith('1024') && where.includes('星圖') && !(f.map_side >= 300) ? [`${where} star-map side panel ${f.map_side}px`] : []),
      ...(f.thread_name !== null && f.thread_name < 80 ? [`${where} chat list thread names cut to ${f.thread_name}px`] : []),
      ...(f.chat_short > 1 ? [`${where} the conversation ends ${f.chat_short}px above the window bottom`] : []),
      ...f.covered.map((x) => `${where} composer or zoom buttons cover ${x}`),
      ...f.map_out.map((x) => `${where} outside the star map: ${x}`),
      ...f.crumbs_over.map((x) => `${where} breadcrumb under the top-right buttons: ${x}`),
      ...f.region.map((x) => `${where} region row: ${x}`),
      ...(where.endsWith(' 檔案庫') && f.crumb?.cut ? [`${where} breadcrumb cuts ${f.crumb.text}`] : []),
      ...(where.startsWith('375') && f.kbd_visible ? [`${where} ${f.kbd_visible} keyboard hints on a touch phone`] : []),
      ...(where.startsWith('375') && !f.help_entry ? [`${where} no help entry`] : []),
    ])
    if (bad.length) throw new Error(`${bad.length} narrow-screen faults\n${bad.slice(0, 60).join('\n')}`)
  },
}
