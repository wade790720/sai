import fs from 'node:fs'

export default function teardown() {
  const root = process.env.E2E_SAI_ROOT
  if (!root || process.env.E2E_SAI_ROOT_OWNED !== '1') return
  for (const dir of [root, `${root}-empty`, `${root}-heavy`]) {
    try {
      fs.rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 })
    } catch (err) {
      console.warn(`e2e teardown: could not delete the scratch root ${dir}: ${String(err)}`)
    }
  }
}
