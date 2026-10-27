import { defineConfig } from '@playwright/test'

/**
 * E2E against an ISOLATED runtime only (TEST-ISOLATION-001/002). Start both by hand first:
 *   runtime: SAI_ROOT=<scratch> SAI_REQUIRE_ISOLATED_ROOT=1 python -m sai.runtime.server --port 8795 --mock
 *   UI:      VITE_SAI_API=http://127.0.0.1:8795 node ui/node_modules/vite/bin/vite.js ui --port 5173 --strictPort
 * (the runtime only accepts the :5173 origin). Never point this at :8787.
 * Uses the installed Edge, so no browser download is needed.
 */
export default defineConfig({
  testDir: './e2e',
  // One isolated runtime, one conversation session: tests must not interleave turns.
  workers: 1,
  timeout: 60_000,
  use: {
    // 127.0.0.1, not localhost: the owner's `npm run dev` listens on [::1]:5173 with the real runtime.
    baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173',
    channel: 'msedge',
    viewport: { width: 1440, height: 900 },
  },
})
