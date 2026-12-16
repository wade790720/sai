#!/usr/bin/env node
// Stands in for the Codex CLI when a verify run is launched with VERIFY_CODEX=1: signed in with ChatGPT,
// no model list, and every `exec` answers SUB_REPLY in the JSON events CodexCliProvider reads. Calls nothing.
// With VERIFY_CODEX_FAIL=1 it lists one model with a large window and every `exec` hits the plan's usage limit,
// so the subscription cools down and chat falls back to a smaller model.
const SUB_REPLY = 'MOCK 訂閱回答：這是測試用的模擬訂閱。'
const FAIL = process.env.VERIFY_CODEX_FAIL === '1'
const [cmd, sub] = process.argv.slice(2)
const ev = (o) => process.stdout.write(JSON.stringify(o) + '\n')

if (cmd === 'login' && sub === 'status') {
  console.log('Logged in using ChatGPT')
} else if (cmd === 'debug' && sub === 'models') {
  const models = FAIL ? [{ slug: 'gpt-verify', visibility: 'list', context_window: 400000 }] : []
  console.log(JSON.stringify({ models }))
} else if (cmd === 'exec' && FAIL) {
  process.stderr.write('MOCK: You have hit your usage limit.\n')
  process.exit(1)
} else if (cmd === 'exec') {
  process.stdin.resume()
  process.stdin.on('data', () => {})
  process.stdin.on('end', () => {
    ev({ type: 'thread.started', thread_id: 'verify-1' })
    ev({ type: 'item.completed', item: { id: 'i1', type: 'agent_message', text: SUB_REPLY } })
    ev({ type: 'turn.completed', usage: { input_tokens: 1, output_tokens: 1 } })
  })
} else {
  process.exit(2)
}
