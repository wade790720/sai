// The region-labels journey: in a region (#/atlas/<region>) no label covers another label, the side panel, the zoom buttons or the composer.
import { expect } from './_page.mjs'

export const REGION_LABELS = {
  async 'region-labels'({ page, proof, meta, api, run }) {
    const measure = () => page.evaluate(() => {
      const svg = document.querySelector('#map')
      const frame = svg.getBoundingClientRect()
      const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true })
      const box = (r) => ({ l: r.left, t: r.top, r: r.right, b: r.bottom })
      const hit = (a, c) => a.l < c.r - 1 && c.l < a.r - 1 && a.t < c.b - 1 && c.t < a.b - 1
      const labels = [...svg.querySelectorAll('text')]
        .filter((t) => t.textContent.trim() && seen(t))
        .map((t) => ({ text: `${t.textContent.trim()} (${t.getAttribute('class')})`, ...box(t.getBoundingClientRect()) }))
        .filter((x) => x.r > x.l && x.b > x.t && x.r > frame.left && x.l < frame.right && x.b > frame.top && x.t < frame.bottom)
      const blocks = [['side panel', '#mapside'], ['zoom', '#zoom button'], ['composer', '#composer .cbox']]
        .flatMap(([name, sel]) => [...document.querySelectorAll(sel)].filter(seen).map((e) => ({ name, ...box(e.getBoundingClientRect()) })))
      const tops = [...svg.querySelectorAll('.dist.foc .top')]
      return {
        region: svg.querySelector('.dist.foc > .dl')?.textContent ?? null,
        labels: labels.length,
        overlaps: labels.flatMap((a, i) => labels.slice(i + 1).filter((c) => hit(a, c)).map((c) => `${a.text} × ${c.text}`)),
        covered: labels.flatMap((a) => blocks.filter((c) => hit(a, c)).map((c) => `${a.text} under ${c.name}`)),
        cut: labels.filter((x) => x.l < frame.left || x.r > frame.right || x.t < frame.top || x.b > frame.bottom).map((x) => x.text),
        nodes: tops.length,
        shownNames: tops.filter((g) => seen(g.querySelector('.tlb'))).length,
        hiddenNames: tops.filter((g) => !seen(g.querySelector('.tlb'))).map((g) => g.querySelector('title')?.textContent ?? ''),
        cutNames: tops.map((g) => [g.querySelector('.tlb').textContent, g.querySelector('title')?.textContent ?? '']).filter(([s, t]) => s !== t).map(([s, t]) => `${s} ← ${t}`),
        nameless: tops.filter((g) => !(g.querySelector('title')?.textContent ?? '').trim()).length,
      }
    })
    const graph = (await api('/v1/world/graph')).body.graph
    const regions = graph.domains.filter((d) => d.lifecycle !== 'REJECTED')
    const found = {}
    const ui = `http://127.0.0.1:${run.ports.ui}`
    // With no region (the empty scenario) there is no region view to open: the star map must offer none.
    if (!regions.length) {
      await page.goto(ui)
      await expect(page.locator('#map')).toBeAttached({ timeout: 120_000 })
      expect(await page.locator('#map .dist:not(.you)').count()).toBe(0)
    }
    for (const lang of ['zh-TW', 'en']) {
      await page.evaluate((l) => localStorage.setItem('sai.ui.locale', l), lang).catch(() => {})
      await page.addInitScript((l) => localStorage.setItem('sai.ui.locale', l), lang)
      for (const [w, h] of [[1440, 900], [1024, 768]]) {
        await page.setViewportSize({ width: w, height: h })
        for (const r of regions) {
          await page.goto(`${ui}/?go=${encodeURIComponent(`district:${r.id}`)}`)
          await expect(page.locator('#stage.lv-district #map .dist.foc')).toHaveCount(1, { timeout: 120_000 })
          // The map is drawn again once the full graph has loaded, as in the screens spec.
          await expect(page.locator('.v84-workspace')).toHaveAttribute('data-map', /^(current|held)$/, { timeout: 60_000 })
          // The camera flies in from the city view; measure once it has stopped.
          let last = ''
          await expect.poll(async () => last === (last = await page.locator('#world').getAttribute('transform')), { intervals: [500], timeout: 20_000 }).toBe(true)
          // The map is drawn again when the full graph arrives, and its labels fade for a moment: wait for every finite fade to end.
          await page.waitForFunction(() => !document.querySelector('#map').getAnimations({ subtree: true })
            .some((a) => a.playState === 'running' && a.effect?.getComputedTiming().iterations !== Infinity), null, { timeout: 20_000 })
          const at = `${lang}-${w}-${r.id}`
          found[at] = await measure()
          await proof(at)
        }
      }
    }
    meta({ scenario: run.scenario, regions: regions.map((r) => r.id), found })
    console.log(JSON.stringify(found, null, 1))
    const bad = Object.entries(found).flatMap(([where, f]) => [
      ...f.overlaps.map((x) => `${where} overlap ${x}`),
      ...f.covered.map((x) => `${where} ${x}`),
      ...f.cut.map((x) => `${where} cut by the map edge ${x}`),
      ...(f.nameless ? [`${where} ${f.nameless} nodes without a name`] : []),
      ...(f.region ? [] : [`${where} no region name`]),
      // Hiding a label always avoids an overlap, so a floor on shown names keeps the view useful (truncated names count as shown).
      ...(where.includes('-1440-') && f.shownNames < 0.8 * f.nodes ? [`${where} shows ${f.shownNames} of ${f.nodes} names, under 80%`] : []),
    ])
    for (const lang of ['zh-TW', 'en']) {
      const narrow = Object.entries(found).filter(([where]) => where.startsWith(`${lang}-1024-`)).map(([, f]) => f)
      const shown = narrow.reduce((n, f) => n + f.shownNames, 0), nodes = narrow.reduce((n, f) => n + f.nodes, 0)
      if (shown < 0.6 * nodes) bad.push(`${lang}-1024 shows ${shown} of ${nodes} names, under 60%`)
    }
    if (bad.length) throw new Error(bad.join('\n'))
  },
}
