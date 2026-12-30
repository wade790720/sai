import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vitest'

it('the composer is solid where its attachments start, so the answer does not show behind them', () => {
  const rule = (file: string, selector: string) =>
    readFileSync(join(__dirname, file), 'utf8').split(`\n${selector} {`)[1].split('}')[0]
  const solidFrom = /linear-gradient\(transparent, var\(--sai-bg\) ([^;]+)\);/.exec(rule('chat.css', '.sn-chat-composer'))![1]
  const top = /padding: (var\([^)]+\))/.exec(rule('../../home/homeUx.css', '.sai-composer--panel'))![1]
  expect(solidFrom).toBe(top)
  // The shell sets its own space under the composer, and a ground there would win over this one.
  expect(rule('../../v84/workspace.css', '.v84r .sn-chat-composer')).not.toContain('background')
})
