// Journey: features/chat.md. Ask on 今天, see the fake model's answer, check the thread was stored.
// Usage: node .claude/skills/verify/scripts/drive-chat.mjs   (env: VERIFY_RUN_ID, VERIFY_HEADED=1 to watch)
import { openSai } from './_page.mjs'

const MOCK_REPLY = 'MOCK 回答：這是測試用的模擬模型。' // ui/e2e/fakeModel.mjs
const question = `verify 問題 ${Date.now()}`
const { page, browser, crumbs, proof, meta, api, out } = await openSai('chat')
try {
  const before = (await api('/v1/conversations?limit=500')).body?.count
  await proof('today')
  await page.getByRole('textbox', { name: '跟 Sai 說說…' }).fill(question)
  await proof('typed')
  await page.getByRole('button', { name: '↑' }).click()
  const thread = page.getByRole('region', { name: '對話內容' })
  await thread.getByRole('heading', { name: question }).waitFor({ timeout: 30_000 })
  await thread.getByText(MOCK_REPLY).waitFor({ timeout: 60_000 })
  await crumbs.getByRole('button', { name: '對話' }).waitFor()
  await proof('answered')

  // Side effect: a new thread holds the question and the answer.
  const after = (await api('/v1/conversations?limit=500')).body
  const mine = after.threads.find((t) => t.title?.includes(question.slice(0, 12)))
  const messages = mine ? (await api(`/v1/conversations/${mine.id}/messages`)).body : null
  const text = JSON.stringify(messages ?? {})
  const stored = Boolean(mine) && text.includes(question) && text.includes(MOCK_REPLY)
  meta({ question, threads_before: before, threads_after: after.count, thread_id: mine?.id ?? null, stored })
  if (!stored) throw new Error(`thread not stored as expected (before ${before}, after ${after.count}, id ${mine?.id})`)
  console.log(`PASS chat: threads ${before} -> ${after.count}, ${mine.id} holds question and answer. Evidence: ${out}`)
} finally {
  await browser.close()
}
