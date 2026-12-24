// The essence-fallback journey: a region's 跨書整理 written by another model than the first in the order says so, and still does after a reload.
import { expect } from './_page.mjs'

export const ESSENCE_FALLBACK = {
  async 'essence-fallback'({ page, side, goto, proof, meta, api, run }) {
    if (!run.codexFails) throw new Error('launch this run with VERIFY_CODEX=1 VERIFY_CODEX_FAIL=1: the journey needs a Codex CLI that fails')
    await goto()
    const post = (p, body) => page.evaluate(async ([url, b]) => {
      const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })
      return res.status
    }, [`http://127.0.0.1:${run.ports.api}${p}`, body])
    const region = page.getByTestId('v85-lib-region-page')
    const note = region.getByRole('note')
    const open = async () => {
      await goto()
      await side.getByRole('button', { name: '檔案庫' }).click()
      await page.getByTestId('v85-region-name').first().click()
      await expect(region.getByTestId('v85-essence')).toBeVisible({ timeout: 20_000 })
    }
    const extract = async () => {
      await region.getByTestId('v85-essence-ask').or(region.getByTestId('v85-essence-again')).first().click()
      await region.getByTestId('v85-essence-agree').check()
      await Promise.all([
        page.waitForResponse((r) => r.url().endsWith('/v1/essence') && r.request().method() === 'POST', { timeout: 60_000 }),
        region.getByTestId('v85-essence-go').click(),
      ])
      await expect(region.getByTestId('v85-essence-sentence').first()).toBeVisible({ timeout: 60_000 })
    }
    const stored = async () => (await api(`/v1/essence?region_id=${encodeURIComponent(await region.getAttribute('data-region-id'))}&language=zh-TW`)).body?.essence
    const facts = {}

    if (await post('/v1/providers/chain', { order: ['local_openai_compatible', 'codex_subscription'], fallback: {} }) !== 200) throw new Error('setting the order failed')
    await open()
    await extract()
    await expect(note).toHaveCount(0)
    facts.normal = (await stored())?.model_switches
    await region.getByTestId('v85-essence-prose').scrollIntoViewIfNeeded()
    await proof('first-model-no-note')

    if (await post('/v1/providers/chain', { order: ['codex_subscription', 'local_openai_compatible'], fallback: {} }) !== 200) throw new Error('setting the order failed')
    await open()
    await extract()
    await expect(note).toContainText('ChatGPT 訂閱 額度用完，改用')
    await note.scrollIntoViewIfNeeded()
    await proof('refused-in-this-run')
    await extract()
    facts.note = await note.allTextContents()
    facts.switched = (await stored())?.model_switches
    await note.scrollIntoViewIfNeeded()
    await expect(note).toContainText('這次讀的檔案庫內容比平常少')
    await proof('while-the-first-model-cools-down', { themes: true })

    await open()
    await expect(note).toHaveText(facts.note)
    await note.scrollIntoViewIfNeeded()
    await proof('after-reload')
    await page.setViewportSize({ width: 768, height: 1024 })
    await note.scrollIntoViewIfNeeded()
    await proof('after-reload-768')
    meta(facts)
    if (facts.normal?.length !== 0 || facts.switched?.length !== 1) throw new Error(`stored switches ${JSON.stringify(facts)}`)
  },
}
