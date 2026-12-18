// The search-proposals journey: a proposal opens the item it names, from 今天 and from 快速搜尋, and is decided there.
// 今天 lists a candidate concept that opens its page. Search opens one concept by Enter and confirms it, opens another
// and rejects it, and opens a link selected on the star map and rejects it. Decided items are no longer 提案 results.
import { expect } from './_page.mjs'

export const SEARCH_PROPOSALS = {
  async 'search-proposals'({ page, goto, proof, api, meta }) {
    await goto()
    const map = page.locator('.v84-workspace')
    await expect(map).toHaveAttribute('data-map', /^(current|held)$/, { timeout: 60_000 })
    const universe = async () => (await api('/v1/universe')).body?.candidates ?? []
    const all = await universe()
    const names = new Map(all.filter((c) => c.kind === 'CONCEPT').flatMap((c) => [[c.id, c.payload?.canonical_name], [c.payload?.id, c.payload?.canonical_name]]))
    const candidates = all.filter((c) => c.kind === 'CONCEPT' && c.status === 'CANDIDATE' && c.governable !== false)
    const links = all.filter((c) => c.kind === 'RELATION' && c.status === 'CANDIDATE' && names.has(c.payload?.source_ref) && names.has(c.payload?.target_ref))
    if (candidates.length < 2 || !links.length) throw new Error('the scenario has no two proposed concepts and a link (use 1m or 3m)')
    // /v1/universe leaves rejected candidates out, so a rejected one reads as gone.
    const statusOf = async (id) => (await universe()).find((c) => c.id === id)?.status ?? 'gone'
    const title = page.locator('#topicView .ttl')
    const confirm = page.getByRole('button', { name: '確認這個概念', exact: true })
    const reject = page.getByRole('button', { name: '拒絕這個概念', exact: true })
    // The concept page fades in and its 確認或拒絕 section sits below the fold: show both before a proof.
    const decideShown = async () => {
      await expect(page.locator('#topicView')).toHaveCSS('opacity', '1', { timeout: 10_000 })
      await page.getByTestId('v84-concept-decide').scrollIntoViewIfNeeded()
    }

    await page.locator('#side [data-go="doc:letter"]').click()
    const rows = page.locator('#v84r-today .srcs a')
    await expect(rows.first()).toBeVisible({ timeout: 20_000 })
    const listed = await rows.allTextContents()
    const kept = candidates.find((c) => listed.includes(c.payload.canonical_name))
    if (!kept) throw new Error(`今天 lists none of the candidate concepts: ${listed.join(', ')}`)
    const keptName = kept.payload.canonical_name
    const dropped = candidates.find((c) => c.id !== kept.id)
    const droppedName = dropped.payload.canonical_name
    // A link to the rejected concept leaves the 提案 list with it, so the link checked last avoids that concept.
    const link = links.find((c) => ![c.payload.source_ref, c.payload.target_ref].some((ref) => ref === dropped.id || ref === dropped.payload.id))
    if (!link) throw new Error(`every proposed link touches ${droppedName}`)
    await proof('today-pending')
    await rows.nth(listed.indexOf(keptName)).click()
    await expect(title).toHaveText(keptName, { timeout: 20_000 })
    await expect(confirm).toBeVisible()
    await decideShown()
    await proof('today-opened')

    const search = page.getByRole('combobox', { name: '快速搜尋' })
    const results = page.locator('#sai-search-results')
    const proposal = (name) => results.getByRole('button', { name: `提案 · ${name}`, exact: true })
    const find = async (text) => {
      // The dialog reads /v1/universe each time it opens; its 提案 rows come from that answer.
      const read = page.waitForResponse((r) => r.url().includes('/v1/universe'))
      await expect(async () => {
        await page.keyboard.press('Control+k')
        await expect(search).toBeVisible({ timeout: 2_000 })
      }).toPass({ timeout: 30_000 })
      await read
      await search.fill(text)
      await expect(results.getByRole('option').first()).toBeVisible({ timeout: 10_000 })
    }
    const pick = async (name) => {
      const option = results.getByRole('option').filter({ has: page.getByRole('button', { name: `提案 · ${name}`, exact: true }) })
      await expect(option).toBeVisible({ timeout: 10_000 })
      await expect(async () => {
        if (await option.getAttribute('aria-selected') !== 'true') await search.press('ArrowDown')
        await expect(option).toHaveAttribute('aria-selected', 'true', { timeout: 500 })
      }).toPass({ timeout: 10_000 })
    }

    await find(keptName)
    await pick(keptName)
    await proof('concept-result')
    await search.press('Enter')
    await expect(results).toBeHidden()
    await expect(title).toHaveText(keptName, { timeout: 20_000 })
    await expect(page.locator('#topicView .meta')).toContainText('候選')
    await expect(confirm).toBeVisible()
    await expect(reject).toBeVisible()
    await decideShown()
    await proof('concept-opened')
    await confirm.click()
    await expect(page.getByTestId('v84-concept-done')).toHaveText(`已確認「${keptName}」。`, { timeout: 30_000 })
    await expect(title).toHaveText(keptName)
    await expect(page.locator('#topicView .meta')).toContainText('你已確認')
    await expect(page.getByTestId('v84-concept-decide')).toHaveCount(0)
    const keptAfter = await statusOf(kept.id)
    if (keptAfter !== 'CONFIRMED') throw new Error(`the concept is ${keptAfter} after 確認這個概念`)
    await proof('concept-confirmed')

    await find(droppedName)
    await pick(droppedName)
    await search.press('Enter')
    await expect(results).toBeHidden()
    await expect(title).toHaveText(droppedName, { timeout: 20_000 })
    await reject.click()
    await expect(page.locator('#ladder')).not.toContainText(droppedName, { timeout: 30_000 })
    await expect(map).toHaveAttribute('data-map', /^(current|held)$/, { timeout: 30_000 })
    const droppedAfter = await statusOf(dropped.id)
    if (droppedAfter !== 'REJECTED' && droppedAfter !== 'gone') throw new Error(`the concept is ${droppedAfter} after 拒絕這個概念`)
    await proof('concept-rejected')

    for (const name of [keptName, droppedName]) {
      await find(name)
      await expect(proposal(name), `${name} is decided, so it is no 提案`).toHaveCount(0)
      await page.keyboard.press('Escape')
      await expect(results).toBeHidden()
    }

    const [from, to] = [names.get(link.payload.source_ref), names.get(link.payload.target_ref)]
    const linkName = `${from}與${to}的關聯`
    await find(linkName)
    await expect(proposal(linkName)).toBeVisible({ timeout: 10_000 })
    await proof('link-result')
    await proposal(linkName).click()
    await expect(results).toBeHidden()
    const panel = page.locator('#mapside')
    await expect(panel.locator('h2')).toHaveText(`${from} → ${to}`, { timeout: 20_000 })
    const rejectLink = panel.getByRole('button', { name: '拒絕這條連結' })
    await expect(rejectLink).toBeVisible()
    await proof('link-opened')
    await rejectLink.click()
    await expect(panel.locator('h2')).not.toHaveText(`${from} → ${to}`, { timeout: 20_000 })
    const linkAfter = await statusOf(link.id)
    if (linkAfter !== 'REJECTED' && linkAfter !== 'gone') throw new Error(`the link is still ${linkAfter} after 拒絕這條連結`)

    await find(linkName)
    await expect(proposal(linkName)).toHaveCount(0)
    await proof('link-rejected-not-listed')
    meta({
      today: listed,
      confirmed: { id: kept.id, name: keptName, status_after: keptAfter },
      rejected: { id: dropped.id, name: droppedName, status_after: droppedAfter },
      link: { id: link.id, name: linkName, status_after: linkAfter },
    })
  },
}
