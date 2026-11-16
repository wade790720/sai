import fs from 'node:fs'

// Each run's scratch root holds the test data and the vite cache (about 60 MB). Delete it when the config made it.
export default function teardown() {
  const root = process.env.E2E_SAI_ROOT
  if (root && process.env.E2E_SAI_ROOT_OWNED === '1') fs.rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 500 })
}
