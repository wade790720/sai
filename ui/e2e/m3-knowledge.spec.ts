import { expect, test } from '@playwright/test'

// M3 main flow (production plan §5 M3): Home → Knowledge zoom → honest empty state or domain view →
// the highlight count equals the runtime's → Esc returns Home.
test('Knowledge opens as a zoom level of the home, on real data', async ({ page, request }) => {
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // no 22:30 review offer mid-test
  })
  await page.goto('/next')

  // The orbit's Knowledge part flies in; the dock does the same.
  await page.locator('.sn-orbit [data-id="knowledge"]').click()
  const crumbs = page.getByRole('navigation', { name: 'Breadcrumb' })
  await expect(crumbs.getByText('Knowledge', { exact: true })).toBeVisible()

  // Either the honest empty state (no synthetic Knowledge, ADR-058) or at least one real domain.
  await expect(page.getByTestId('k-empty').or(page.locator('.sn-k-root .k2-node.k-domain').first())).toBeVisible()

  // Amber = the person's highlights: the count is the runtime's own list.
  const api = process.env.E2E_API ?? 'http://127.0.0.1:8795'
  const res = await request.get(`${api}/v1/highlights?limit=500`, { headers: { Origin: 'http://localhost:5173' } })
  expect(res.ok()).toBe(true)
  const { count } = (await res.json()) as { count: number }
  await expect(page.getByTestId('k-hl-count')).toHaveAttribute('data-count', String(count))

  // Esc goes up one level at a time; from the Universe it returns Home.
  await page.locator('body').press('Escape')
  await expect(page.locator('.sn-k-root')).toHaveCount(0)
  await expect(page.locator('.sn-orbit')).toBeVisible()
  await expect(crumbs.getByText('Knowledge', { exact: true })).toHaveCount(0)
})

test('/next?view=knowledge opens Knowledge directly', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('sai.firstRun.done', '1')
    localStorage.setItem('sai.ui.locale', 'en')
    localStorage.setItem('sai.daily.eveningOffered', new Date().toLocaleDateString('sv')) // no 22:30 review offer mid-test
  })
  await page.goto('/next?view=knowledge')
  // The startup gate can take a few seconds on a cold runtime.
  await expect(page.getByTestId('k-hl-count')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByRole('navigation', { name: 'Breadcrumb' }).getByText('Knowledge', { exact: true })).toBeVisible()
})
