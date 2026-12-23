// The narrow-screens journey: 今天, 對話, 檔案庫, 星圖 and a source page at 1440×900, 1024×768 and 768×1024, the smallest window Sai supports.
// On each it lists the elements whose right edge passes the window, the main column width, the page title's line count,
// the chat list's thread names, the star map's side panel, the elements at the right edge near y=590, the controls the composer or the zoom buttons cover with the page scrolled to its end,
// breadcrumbs under the top-right buttons, a cut 檔案庫 breadcrumb, region-row items on too many lines, and star-map regions outside the map. The star map is also measured after the window narrows under it.
// Under 1120 the chat list is driven by keyboard and by mouse: focus in and back out, a click outside, its close button, and the toggle at the end of a long conversation.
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
    // A row scrolled out of its own scroller is not on screen, so nothing covers it there.
    const scrolledOut = (e, y) => {
      for (let p = e.parentElement; p; p = p.parentElement) {
        const r = p.getBoundingClientRect()
        if (/auto|scroll/.test(getComputedStyle(p).overflowY) && (y < r.top || y > r.bottom)) return true
      }
      return false
    }
    const covered = [...document.querySelectorAll('button, a[href], input, select')].filter((b) => seen(b) && !overlays.some((o) => o.contains(b)) && !b.closest('#side, #top')).filter((b) => {
      const r = b.getBoundingClientRect()
      if (!(r.width > 0 && r.height > 0 && r.top < innerHeight && r.bottom > 0) || scrolledOut(b, r.top + r.height / 2)) return false
      const top = document.elementFromPoint(r.left + r.width / 2, Math.min(r.top + r.height / 2, innerHeight - 1))
      return top && overlays.some((o) => o.contains(top))
    }).map((b) => `${label(b)} "${(b.textContent || b.getAttribute('aria-label') || '').trim().slice(0, 16)}"`)
    const field = [...document.querySelectorAll('#composer input, #composer textarea, .sai-composer textarea')].find(seen)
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
    // The part of the map the side panel leaves free, and the labels its left or right edge cuts through. Under 1024 the panel is below the map.
    const beside = m && side && seen(side) && side.getBoundingClientRect().top < m.bottom - 1
    const free = m && { left: m.left, right: beside ? Math.min(m.right, side.getBoundingClientRect().left) : m.right }
    const mapCut = free ? [...document.querySelectorAll('#map text')].filter((e) => {
      const r = e.getBoundingClientRect()
      return seen(e) && r.right > free.left && r.left < free.right && (r.left < free.left - 0.5 || r.right > free.right + 0.5)
    }).map((e) => {
      const r = e.getBoundingClientRect()
      return { fault: e.textContent.trim(), pct: Math.round(100 * (1 - (Math.min(r.right, free.right) - Math.max(r.left, free.left)) / r.width)) }
    }) : []
    return {
      vw, scroll_width: document.documentElement.scrollWidth, over, title: h1?.textContent.trim().slice(0, 30) ?? null, title_lines: lines,
      composer_field: field ? Math.round(field.getBoundingClientRect().width) : null,
      column: column ? Math.round(column.getBoundingClientRect().width) : null,
      thread_name: names.length ? Math.round(Math.min(...names)) : null, map_side: side && seen(side) ? Math.round(side.getBoundingClientRect().width) : null,
      chat_short: chatMain && seen(chatMain) ? Math.round(chat.getBoundingClientRect().height - chatMain.getBoundingClientRect().height) : 0, edge, covered, side_past: side && seen(side) ? Math.max(0, Math.round(side.getBoundingClientRect().right - vw)) : 0, map_width: free && Math.round(free.right - free.left), map_height: m && Math.round(m.height), map_cut: mapCut, map_out: mapOut, crumbs_over: crumbsOver, region,
      crumb: here ? { text: here.textContent, cut: here.scrollWidth > here.clientWidth } : null,
    }
  })
  await page.evaluate(() => { for (const e of document.querySelectorAll('#stage *')) if (e.scrollTop) e.scrollTop = 0 })
  return found
}

const SIZES = [
  { name: '1440', width: 1440, height: 900 },
  { name: '1024', width: 1024, height: 768 },
  { name: '768', width: 768, height: 1024 },
]

export const NARROW_SCREENS = {
  async 'narrow-screens'({ page, side, crumbs, goto, run, meta, proof, api, faults }) {
    const found = {}
    const scrolled = {}
    const concept = (await api('/v1/universe')).body.candidates.find((c) => c.kind === 'CONCEPT')
    for (const size of SIZES) {
      await page.setViewportSize({ width: size.width, height: size.height })
      const look = async (where) => {
        await page.waitForTimeout(900)
        found[`${size.name} ${where}`] = await measure(page)
        await proof(`${size.name}-${where}`)
      }
      // Opening a page by its sidebar button's accessible name fails when a narrow window hides the label from it.
      const open = async (name) => {
        await expect(async () => {
          await side.getByRole('button', { name: new RegExp(`^${name}`) }).click()
          await expect(crumbs.getByRole('button').last()).toHaveText(name, { timeout: 2_000 })
        }).toPass({ timeout: 20_000 })
      }
      await goto()
      await look('今天')
      await open('檔案庫')
      await expect(page.getByTestId('v85-lib-home')).toBeVisible({ timeout: 30_000 })
      await look('檔案庫')
      await page.getByRole('button', { name: /^行銷retention 0007 / }).click()
      await expect(page.getByRole('heading', { name: /^行銷retention 0007/, level: 1 })).toBeVisible()
      await look('來源頁')
      await open('對話')
      await expect(page.locator('.sn-chat-main')).toBeVisible({ timeout: 20_000 })
      await look('對話')
      // Under 1120px the chat list opens over the conversation from 對話列表, and picking a thread closes it.
      const list = page.getByRole('complementary', { name: '對話', exact: true })
      if (size.width <= 1120) {
        await expect(list).toBeHidden()
        await page.getByRole('button', { name: '對話列表', expanded: false }).click()
        await expect(list).toBeVisible()
        await look('對話-列表')
        // A pointer pick leaves the composer alone, so a tablet raises no keyboard over the picked conversation.
        const pick = list.getByRole('button', { name: /^關於/ }).first()
        await pick.click()
        await expect(list).toBeHidden()
        const toggle = page.getByRole('button', { name: '對話列表', exact: true })
        await expect(toggle).toHaveAttribute('aria-expanded', 'false')
        await expect(toggle).toBeFocused()
        // Keyboard: Enter on 對話列表 moves the focus into the list, Escape closes it and gives the focus back to the toggle.
        const inList = () => list.evaluate((e) => e.contains(document.activeElement))
        await toggle.focus()
        await page.keyboard.press('Enter')
        await expect(list).toBeVisible()
        await expect.poll(inList, { timeout: 2_000, message: `${size.name} focus moves into the opened chat list` }).toBe(true)
        await page.keyboard.press('Escape')
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        // Saving a rename with Enter puts the focus on that row's "…" and opens no menu; one Escape then closes the list.
        await page.keyboard.press('Enter')
        await expect(list).toBeVisible()
        const tid = await list.locator('.sn-chat-item').first().getAttribute('data-thread')
        const more = list.locator(`.sn-chat-item[data-thread="${tid}"] [aria-haspopup="menu"]`)
        await more.click()
        await page.getByRole('menuitem', { name: '重新命名' }).click()
        // A new title each run, so the rename really saves and the list reloads under the focus.
        const renamed = `改名 ${size.name} ${Date.now()}`
        await list.getByRole('textbox', { name: '重新命名' }).fill(renamed)
        await page.keyboard.press('Enter')
        // Read at once: a menu opened by mistake was closed again within 50ms by the list reload after the save.
        const opened = await page.getByRole('menu').count()
        if (opened) throw new Error(`${size.name} saving a rename with Enter opens the row menu`)
        await expect(list.locator(`.sn-chat-item[data-thread="${tid}"] .sn-chat-item-name`)).toHaveText(renamed)
        await page.waitForTimeout(300)
        await expect(page.getByRole('menu')).toHaveCount(0)
        await expect(more).toBeFocused()
        await page.keyboard.press('Escape')
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        // Enter on a thread closes the list and moves the focus to the composer. 1m's thread 20 has a 3000-character answer.
        await page.keyboard.press('Enter')
        await expect.poll(inList, { timeout: 2_000 }).toBe(true)
        await list.getByRole('button', { name: /^關於.+的討論 20(?!\d)/ }).focus()
        await page.keyboard.press('Enter')
        await expect(list).toBeHidden()
        await expect(page.getByRole('textbox', { name: '問 Sai…' })).toBeFocused()
        // At the end of a long conversation the toggle is still on screen and on top.
        await page.waitForTimeout(900)
        const rest = await page.locator('.sn-chat-scroll').evaluate((e) => { e.scrollTop = e.scrollHeight; return e.scrollHeight - e.clientHeight })
        if (rest < 200) throw new Error(`${size.name} thread 20 is not longer than the window (${rest}px to scroll)`)
        await page.waitForTimeout(300)
        const reach = await toggle.evaluate((b) => {
          const r = b.getBoundingClientRect()
          return r.top >= 0 && r.bottom <= innerHeight && b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))
        })
        scrolled[size.name] = { scrolled: rest, toggle_reachable: reach }
        await proof(`${size.name}-對話-捲到底`)
        // The sticky header shows the panel's glow through it, in both themes.
        await page.locator('#bTheme').click()
        await page.waitForTimeout(400)
        await proof(`${size.name}-對話-捲到底-另一主題`)
        await page.locator('#bTheme').click()
        if (!reach) throw new Error(`${size.name} 對話列表 is off screen after scrolling a long conversation to its end`)
        // A click outside the list closes it; so does the list's own close button.
        await toggle.click()
        await expect(list).toBeVisible()
        const box = await list.boundingBox()
        await page.mouse.click(box.x + box.width + 12, box.y + box.height / 2)
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        await toggle.click()
        await list.getByRole('button', { name: '關閉對話列表' }).click()
        await expect(list).toBeHidden()
        await expect(toggle).toBeFocused()
        // Left open, the list does not come back over the conversation after the window widens past 1120 and narrows again.
        await toggle.click()
        await page.setViewportSize({ width: 1440, height: 900 })
        await expect(list).toBeVisible()
        await page.setViewportSize({ width: size.width, height: size.height })
        await expect(list).toBeHidden()
      } else {
        await expect(list).toBeVisible()
      }
      await open('星圖')
      await expect(page.locator('#map .youl')).toBeVisible({ timeout: 20_000 })
      await page.waitForTimeout(1_500)
      await look('星圖')
      if (size.name === '1440') {
        await page.setViewportSize({ width: 1024, height: 768 })
        await page.waitForTimeout(1_500)
        await look('星圖-視窗縮窄後')
        await page.setViewportSize({ width: size.width, height: size.height })
      }
      if (size.name === '768') {
        // A real click on the middle of the field and real keys: a field that something covers takes neither.
        const field = await page.locator('#cin').boundingBox()
        const question = '從星圖問一句'
        await page.mouse.click(field.x + field.width / 2, field.y + field.height / 2)
        await page.keyboard.type(question)
        await expect(page.locator('#cin')).toHaveValue(question)
        await proof('768-星圖-輸入')
        await page.keyboard.press('Enter')
        await expect(page.getByRole('region', { name: '對話內容' }).getByRole('heading', { name: question })).toBeVisible({ timeout: 30_000 })
        await proof('768-星圖-送出後')
      }
      await page.goto(`http://127.0.0.1:${run.ports.ui}/?go=${encodeURIComponent(`concept:${concept.id}`)}`)
      await expect(page.locator('#tdoc h1')).toBeVisible({ timeout: 30_000 })
      await look('概念頁')
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    meta({ found, scrolled })
    console.log(JSON.stringify({ found, scrolled }, null, 1))
    faults.push(...Object.entries(found).flatMap(([where, f]) => [
      ...f.over.map((x) => `${where} past the right edge: ${x}`),
      ...(f.scroll_width > f.vw ? [`${where} page scrolls sideways: ${f.scroll_width} > ${f.vw}`] : []),
      ...(f.title_lines > 1 ? [`${where} title on ${f.title_lines} lines: ${f.title}`] : []),
      ...(where.startsWith('1024') && !where.includes('星圖') && !(f.column >= 560) ? [`${where} main column ${f.column}px`] : []),
      // 星圖 has no reading column. Its text sits in the side panel, so at 1024 the panel keeps its width, and map_out checks the map itself.
      ...(where.startsWith('1024') && where.includes('星圖') && !(f.map_side >= 300) ? [`${where} star-map side panel ${f.map_side}px`] : []),
      ...(!(f.composer_field >= 120) ? [`${where} composer field ${f.composer_field}px`] : []),
      ...(f.thread_name !== null && f.thread_name < 80 ? [`${where} chat list thread names cut to ${f.thread_name}px`] : []),
      ...(f.chat_short > 1 ? [`${where} the conversation ends ${f.chat_short}px above the window bottom`] : []),
      ...f.covered.map((x) => `${where} composer or zoom buttons cover ${x}`),
      // The stage clips the panel, so `over` leaves it out.
      ...(f.side_past ? [`${where} side panel ends ${f.side_past}px past the right edge`] : []),
      ...(f.map_width !== null && f.map_width < 300 ? [`${where} star map ${f.map_width}px wide beside the side panel`] : []),
      ...(f.map_height !== null && f.map_height < 300 ? [`${where} star map ${f.map_height}px high`] : []),
      ...f.map_cut.map((x) => ({ ...x, fault: `${where} label cut by the star map's edge: ${x.fault}` })),
      ...f.map_out.map((x) => `${where} outside the star map: ${x}`),
      ...f.crumbs_over.map((x) => `${where} breadcrumb under the top-right buttons: ${x}`),
      ...f.region.map((x) => `${where} region row: ${x}`),
      ...(where.endsWith(' 檔案庫') && f.crumb?.cut ? [`${where} breadcrumb cuts ${f.crumb.text}`] : []),
    ]))
  },
}
