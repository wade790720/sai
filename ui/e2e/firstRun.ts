import type { Page } from '@playwright/test'

const answer = (needed: boolean) => ({ ok: true, tenant_id: 'e2e', done: !needed, empty: needed, needed })

/** The first-run flow belongs to an empty Workspace. A spec that is not about it answers "not needed". */
export async function setFirstRun(page: Page, needed: boolean) {
  await page.route('**/v1/first-run', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: answer(needed), headers: { 'access-control-allow-origin': '*' } })
    : route.continue())
}

export const skipFirstRun = (page: Page) => setFirstRun(page, false)
