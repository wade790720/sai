// The starmap-labels journey: overlap, glow, unknown and side-panel checks on the star map and 地形, in zh-TW and en.
import { expect } from './_page.mjs'

export const STARMAP_LABELS = {
  async 'starmap-labels'({ page, side, crumbs, goto, proof, meta, api, run, faults: report }) {
    const measure = () => page.evaluate(() => {
      const terrain = document.querySelector('#terrain.on svg')
      const svg = terrain || document.querySelector('#map')
      const frame = svg.getBoundingClientRect()
      const name = (t) => t.matches(terrain ? '.tpk' : '.dist > .dl')
      const box = (r) => ({ l: r.left, t: r.top, r: r.right, b: r.bottom })
      const labels = [...svg.querySelectorAll('text')]
        .filter((t) => t.textContent.trim() && t.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
        .map((t) => ({ t, text: `${t.textContent.trim()} (${t.getAttribute('class')})`, name: name(t), ...box(t.getBoundingClientRect()) }))
        .filter((x) => x.r > x.l && x.b > x.t && x.r > frame.left && x.l < frame.right && x.b > frame.top && x.t < frame.bottom)
      // How much of the smaller of the two boxes the other one hides.
      const pct = (a, c) => Math.round(100 * (Math.min(a.r, c.r) - Math.max(a.l, c.l)) * (Math.min(a.b, c.b) - Math.max(a.t, c.t)) / Math.min((a.r - a.l) * (a.b - a.t), (c.r - c.l) * (c.b - c.t)))
      const pairs = labels.flatMap((a, i) => labels.slice(i + 1).filter((c) => a.l < c.r - 1 && c.l < a.r - 1 && a.t < c.b - 1 && c.t < a.b - 1).map((c) => ({ fault: `${a.text} × ${c.text}`, pct: pct(a, c) })))
      const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true })
      const m = document.querySelector('#world').getScreenCTM()
      const glows = [...svg.querySelectorAll(terrain ? '.tfogglow, .tsai' : '.nglow')].filter(seen).map((c) => { const r = c.getBoundingClientRect(); return { x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2, r: r.width / 2, sai: c.matches('.tsai') } })
        .concat(terrain ? [] : [{ x: m.e, y: m.f, r: 80 * m.a, sai: true }])
      // How far a name reaches into a glow: 100% is its centre.
      const deep = (a, g) => 100 * (1 - Math.hypot(g.x - Math.max(a.l, Math.min(g.x, a.r)), g.y - Math.max(a.t, Math.min(g.y, a.b))) / g.r)
      const covered = labels.filter((a) => a.name).flatMap((a) => glows.filter((g) => deep(a, g) > 0)
        .map((g) => ({ fault: `${a.text} under ${g.sai ? 'Sai' : '?'}`, pct: Math.round(deep(a, g)) })))
      // On 地形 the peaks keep their place, so only the star map keeps its labels off the composer.
      const composer = box(document.querySelector('#composer .cbox').getBoundingClientRect())
      const underComposer = terrain ? [] : labels.filter((a) => a.l < composer.r - 1 && composer.l < a.r - 1 && a.t < composer.b - 1 && composer.t < a.b - 1).map((a) => ({ fault: `${a.text} under composer`, pct: pct(a, composer) }))
      const unknowns = [...svg.querySelectorAll(terrain ? '.tfogg' : '.neb:not(.hidden)')]
      const inside = (x) => x.l >= frame.left && x.r <= frame.right && x.t >= frame.top && x.b <= frame.bottom
      const unknownsVisible = unknowns.map((g) => g.querySelector(terrain ? '.tfog' : '.nring')).filter((c) => seen(c) && inside(box(c.getBoundingClientRect()))).length
      const panel = document.querySelector('#mapside')
      const edge = panel.getBoundingClientRect().right - parseFloat(getComputedStyle(panel).paddingRight)
      const wide = [...panel.querySelectorAll('*')].filter((e) => e.getClientRects().length && e.getBoundingClientRect().right > edge + 1)
        .map((e) => `${e.tagName}.${e.className}`)
      return {
        hiddenNames: terrain ? [] : [...svg.querySelectorAll('.dist.lhide > .dl')].map((t) => t.textContent),
        clippedNames: labels.filter((x) => x.name && !inside(x)).map((x) => x.text),
        mode: terrain ? 'terrain' : 'graph', labels: labels.length, names: labels.filter((x) => x.name).map((x) => x.text),
        overlaps: pairs, namesUnderGlow: covered, underComposer, unknowns: unknowns.length, unknownsVisible,
        panel: { scrollWidth: panel.scrollWidth, clientWidth: panel.clientWidth, scrollLeft: panel.scrollLeft, wide: [...new Set(wide)] },
      }
    })
    // The map moves its camera and its labels fade in one after the other, for longer on a busy machine: measured only once
    // every fade has ended and the labels stand still.
    const still = async (view = '#map') => {
      await page.evaluate(() => { delete window.lastLabels })
      await page.waitForFunction((view) => {
        const labels = [...document.querySelectorAll(`${view} text`)]
          .filter((t) => t.textContent.trim() && t.checkVisibility({ opacityProperty: true, visibilityProperty: true }))
        const now = labels.map((t) => { const r = t.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)] }).join(' ')
        const fading = document.getAnimations().some((a) => a.playState === 'running' && a.effect.getComputedTiming().endTime !== Infinity)
        const same = !fading && now !== '' && now === window.lastLabels
        window.lastLabels = now
        return same
      }, view, { polling: 500, timeout: 30_000 })
    }
    const found = {}
    const graph = (await api('/v1/world/graph')).body.graph
    const linked = (await api('/v1/world/links')).body
    const long = '名字很長的區域SomeVeryLongRegionNameNoSpace'
    const target = graph.domains.find((d) => d.lifecycle !== 'REJECTED' && JSON.stringify(linked).includes(d.id)) || graph.domains[0]
    const rename = async (name) => {
      const res = await page.request.patch(`http://127.0.0.1:${run.ports.api}/v1/world/domains/${target.id}`, {
        data: { display_name: name }, headers: { Origin: `http://127.0.0.1:${run.ports.ui}`, 'Content-Type': 'application/json' },
      })
      expect(res.ok(), await res.text()).toBeTruthy()
    }
    const zh = async () => {
      await goto()
      await side.getByRole('button', { name: /^星圖/ }).click()
      await expect(crumbs.getByRole('button')).toHaveText(['星圖'], { timeout: 20_000 })
    }
    const en = async () => {
      await page.goto(`http://127.0.0.1:${run.ports.ui}/`)
      await side.getByRole('button', { name: /^Star map/ }).click({ timeout: 60_000 })
      await expect(page.locator('#map .orb')).toBeVisible({ timeout: 20_000 })
    }
    for (const [lang, openMap] of [['', zh], ['en-', en]]) {
      if (lang) await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'en'))
      for (const [w, h, label] of [[1440, 900, ''], [1024, 900, ''], [1024, 700, '-700'], [768, 1024, ''], [1024, 900, '-long'], [768, 1024, '-long']]) {
        const at = `${lang}${w}${label}`
        if (label === '-long') await rename(long)
        await page.setViewportSize({ width: w, height: h })
        await openMap()
        await still()
        found[`${at}-graph`] = await measure()
        await proof(`${at}-graph`)
        await page.locator('#mapside').evaluate((p) => { p.scrollLeft = 200 })
        await page.locator('#mapside [data-vm="terrain"]').click()
        await still('#terrain.on svg')
        found[`${at}-terrain`] = await measure()
        await proof(`${at}-terrain`)
        await page.locator('#mapside [data-vm="star"]').click()
        await expect(page.locator('#terrain.on')).toHaveCount(0)
        await still()
        found[`${at}-graph-again`] = await measure()
        if (label === '-long') await rename(null)
      }
      // A window narrowed under an open map refits the camera, and the captions must stay apart and inside after it.
      await page.setViewportSize({ width: 1440, height: 900 })
      await openMap()
      await still()
      await page.setViewportSize({ width: 1024, height: 768 })
      await still()
      found[`${lang}1440-to-1024-graph`] = await measure()
      await proof(`${lang}1440-to-1024-graph`)
    }
    // Questions with no source behind the answer fill the map with unknowns.
    for (const about of ['火山', '潮汐', '陶藝', '極光', '茶葉', '風箏']) {
      const res = await page.request.post(`http://127.0.0.1:${run.ports.api}/v1/chat`, {
        data: { input: `${about}是怎麼來的？` }, headers: { Origin: `http://127.0.0.1:${run.ports.ui}` }, timeout: 60_000,
      })
      expect(res.ok(), await res.text()).toBeTruthy()
    }
    await page.setViewportSize({ width: 1024, height: 768 })
    await en()
    await still()
    const crowded = await measure()
    await proof('en-1024-graph-crowded')
    await page.setViewportSize({ width: 768, height: 1024 })
    await en()
    await still()
    const crowded768 = await measure()
    await proof('en-768-graph-crowded')
    // At the fitted zoom no name comes near the composer, so the lowest name is dragged onto it.
    const drag = await page.evaluate(() => {
      const mid = (e) => { const r = e.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 } }
      const svg = document.querySelector('#map'), frame = svg.getBoundingClientRect(), to = mid(document.querySelector('#composer .cbox'))
      const name = [...svg.querySelectorAll('.dist:not(.lhide) > .dl')].map(mid).sort((a, c) => c.y - a.y)[0]
      for (let y = frame.top + 20; y < to.y; y += 20) for (let x = frame.left + 20; x < frame.right; x += 20) if (document.elementFromPoint(x, y) === svg) return { x, y, dx: to.x - name.x, dy: to.y - name.y }
    })
    await page.mouse.move(drag.x, drag.y)
    await page.mouse.down()
    await page.mouse.move(drag.x + drag.dx, drag.y + drag.dy, { steps: 5 })
    await page.mouse.up()
    await still()
    const dragged = (await measure()).underComposer.filter((x) => x.fault.includes(' (dl) '))
    await proof('en-768-graph-dragged')
    report.push(...dragged.map((x) => ({ ...x, fault: `en-768 after a drag ${x.fault}` })))
    meta({ found, crowded, crowded768, dragged, renamed: target.id })
    console.log(JSON.stringify({ found, crowded, crowded768 }, null, 1))
    const faults = (all) => Object.entries(all).flatMap(([where, f]) => [
      ...f.overlaps.map((x) => ({ ...x, fault: `${where} overlap ${x.fault}` })),
      ...f.namesUnderGlow.map((x) => ({ ...x, fault: `${where} ${x.fault}` })),
      ...f.underComposer.map((x) => ({ ...x, fault: `${where} ${x.fault}` })),
      ...(f.unknownsVisible < f.unknowns ? [`${where} ${f.unknowns - f.unknownsVisible} of ${f.unknowns} unknowns hidden or outside the map`] : []),
      ...(f.panel.scrollWidth > f.panel.clientWidth ? [`${where} panel scrollWidth ${f.panel.scrollWidth} > ${f.panel.clientWidth}`] : []),
      ...(f.panel.scrollLeft ? [`${where} panel scrollLeft ${f.panel.scrollLeft}`] : []),
      ...f.hiddenNames.map((x) => `${where} region name hidden ${x}`),
      ...f.clippedNames.map((x) => `${where} region name cut by the map edge ${x}`),
      ...(f.names.length ? [] : [`${where} no region name shown`]),
    ])
    if (crowded.unknowns < 6) throw new Error(`the questions left ${crowded.unknowns} unknowns on the map, expected at least 6`)
    report.push(...faults({ ...found, crowded, crowded768 }))
  },
}
