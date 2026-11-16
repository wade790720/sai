import { defineConfig } from '@playwright/test'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

/**
 * E2E against an ISOLATED mock runtime only (TEST-ISOLATION-001/002). `npm run test:e2e` starts it:
 * e2e/serve.mjs writes the 1-month test data into a fresh scratch SAI_ROOT, then starts vite with
 * SAI_AUTOSTART=isolated, which starts the runtime. Its only model is the MOCK server in e2e/fakeModel.mjs. Never :8787.
 * Workers inherit this process's env, so the scratch root is made once per run.
 */
const UI_PORT = process.env.E2E_UI_PORT ??= '18810'
const API_PORT = process.env.E2E_API_PORT ??= '18811'
process.env.E2E_MODEL_PORT ??= '18812' // e2e/fakeModel.mjs, the MOCK model
// A root the config makes is deleted by e2e/teardown.ts; one from the shell is left alone. `--list` starts nothing, so it makes none.
if (!process.env.E2E_SAI_ROOT && !process.argv.includes('--list')) {
  process.env.E2E_SAI_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-e2e-'))
  process.env.E2E_SAI_ROOT_OWNED = '1'
}
const ROOT = process.env.E2E_SAI_ROOT ?? ''
process.env.E2E_API = `http://127.0.0.1:${API_PORT}`

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/warmup.ts',
  globalTeardown: './e2e/teardown.ts',
  // One isolated runtime, one conversation session: tests must not interleave turns.
  workers: 1,
  timeout: 60_000,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  expect: {
    // For the baseline screenshots (a later PR adds the spec and the images under e2e/__screenshots__):
    // no animation, no caret, one OS per baseline set. Update them with `npm run test:e2e -- --update-snapshots`.
    toHaveScreenshot: { animations: 'disabled', caret: 'hide', scale: 'css' },
  },
  snapshotPathTemplate: '{testDir}/__screenshots__/{platform}/{testFilePath}/{arg}{ext}',
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    // The installed Edge on Windows (no browser download); Playwright's Chromium on the Linux runner.
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    viewport: { width: 1440, height: 900 },
    locale: 'zh-TW',
    timezoneId: 'Asia/Taipei',
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'node e2e/serve.mjs',
    // Ready when the runtime vite started answers, not just vite.
    url: `http://127.0.0.1:${API_PORT}/v1/status`,
    reuseExistingServer: false,
    timeout: 180_000,
    stdout: process.env.E2E_VITE_LOG ? 'pipe' : 'ignore',
    stderr: 'pipe',
    env: {
      SAI_AUTOSTART: 'isolated',
      SAI_ROOT: ROOT,
      SAI_RUNTIME_PORT: API_PORT,
      VITE_SAI_API: `http://127.0.0.1:${API_PORT}`,
      SAI_ALLOWED_ORIGINS: `http://127.0.0.1:${UI_PORT}`,
      SAI_VITE_CACHE_DIR: path.join(ROOT, 'vite-cache'),
    },
  },
})
