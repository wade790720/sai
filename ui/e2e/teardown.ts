import fs from 'node:fs'

// Each run's scratch root holds the test data and the vite cache (about 60 MB). Delete it when the config made it.
// A root that will not go (a file still held open) is left with a warning: cleanup must not fail a green run.
export default function teardown() {
  const root = process.env.E2E_SAI_ROOT
  if (!root || process.env.E2E_SAI_ROOT_OWNED !== '1') return
  // The screen servers' roots (playwright.config.ts) sit beside it.
  for (const dir of [root, `${root}-empty`, `${root}-heavy`]) {
    try {
      fs.rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 })
    } catch (err) {
      console.warn(`e2e teardown: could not delete the scratch root ${dir}: ${String(err)}`)
    }
  }
}
