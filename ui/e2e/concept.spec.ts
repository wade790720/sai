import { expect, test, type Page } from '@playwright/test'
import { skipFirstRun } from './firstRun'

// The concept actions on the star-map concept page, against the isolated runtime and its 1-month test data
// (playwright.config.ts). This spec changes data: it adds one concept to a second 區域.

type Graph = { domains: { id: string; label: string; display_name?: string | null; lifecycle: string }[]; placements: { knowledge_ref: string; domain_ref: string; lifecycle: string }[] }
type Universe = { candidates: { id: string; kind: string; status: string; title: string; display_title?: string }[] }

async function read<T>(page: Page, path: string): Promise<T> {
  const res = await page.request.get(`${process.env.E2E_API}${path}`)
  expect(res.ok()).toBe(true)
  return (await res.json()) as T
}

/** A concept placed in one 區域 of at most a few concepts, so the map draws it, and a 區域 it is not in. */
async function pickConcept(page: Page) {
  const graph = (await read<{ graph: Graph }>(page, '/v1/world/graph')).graph
  const universe = await read<Universe>(page, '/v1/universe')
  const live = graph.placements.filter((p) => p.lifecycle !== 'REJECTED')
  const domains = graph.domains.filter((d) => d.lifecycle !== 'REJECTED')
  const size = (id: string) => live.filter((p) => p.domain_ref === id).length
  const concepts = universe.candidates.filter((c) => c.kind === 'CONCEPT' && c.status !== 'REJECTED')
  const placed = concepts
    .map((c) => ({ c, in: [...new Set(live.filter((p) => p.knowledge_ref === c.id).map((p) => p.domain_ref))] }))
    .filter((x) => x.in.length === 1 && domains.some((d) => d.id === x.in[0]))
    .sort((a, b) => size(a.in[0]) - size(b.in[0]))
  const first = placed[0]
  expect(first, 'the test data has a concept in exactly one 區域').toBeTruthy()
  const other = domains.find((d) => !first.in.includes(d.id))!
  expect(other, 'the test data has a second 區域').toBeTruthy()
  return { id: first.c.id, title: first.c.display_title || first.c.title, to: other.display_name?.trim() || other.label, toId: other.id }
}

test('在星圖把一個概念加入另一個區域，重新整理後還在', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/')
  const pick = await pickConcept(page)
  await page.goto(`/?go=${encodeURIComponent(`concept:${pick.id}`)}`)
  const regions = page.getByTestId('v84-concept-regions')
  await expect(page.locator('#tdoc h1')).toHaveText(pick.title, { timeout: 30_000 })
  await expect(regions).not.toContainText(pick.to)
  await page.getByRole('combobox', { name: '加入其他區域' }).click()
  await page.getByRole('option', { name: pick.to, exact: true }).click()
  await expect(page.getByTestId('v84-concept-done')).toHaveText(`已加入「${pick.to}」。`, { timeout: 30_000 })
  await expect(regions).toContainText(pick.to)
  // The runtime holds it, and a reload shows it.
  const graph = (await read<{ graph: Graph }>(page, '/v1/world/graph')).graph
  expect(graph.placements.some((p) => p.knowledge_ref === pick.id && p.domain_ref === pick.toId && p.lifecycle !== 'REJECTED')).toBe(true)
  await page.reload()
  await page.goto(`/?go=${encodeURIComponent(`concept:${pick.id}`)}`)
  await expect(page.locator('#tdoc h1')).toHaveText(pick.title, { timeout: 30_000 })
  await expect(page.getByTestId('v84-concept-regions')).toContainText(pick.to)
})

test('?view=knowledge 進到星圖，所有畫面沒有知識地圖', async ({ page }) => {
  await skipFirstRun(page)
  await page.addInitScript(() => localStorage.setItem('sai.ui.locale', 'zh-TW'))
  await page.goto('/?view=knowledge')
  await expect(page.getByRole('navigation', { name: '目前位置與導覽路徑' })).toContainText('星圖', { timeout: 30_000 })
  await expect(page.locator('.v84r-panelbar')).toHaveCount(0)
  await page.keyboard.press('g')
  await expect(page.locator('#v84indexList')).toContainText('待你確認')
  await expect(page.locator('#v84indexList')).not.toContainText('知識地圖')
})
