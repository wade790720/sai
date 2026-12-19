import { defineConfig } from '@playwright/test'
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

// TEST-ISOLATION-001/002: e2e runs only against an isolated mock runtime, never :8787.
// Workers inherit this process's env, so the scratch root is made once per run.
const UI_PORT = process.env.E2E_UI_PORT ??= '18810'
const API_PORT = process.env.E2E_API_PORT ??= '18811'
const MODEL_PORT = process.env.E2E_MODEL_PORT ??= '18812'
if (!process.env.E2E_SAI_ROOT && !process.argv.includes('--list')) {
  process.env.E2E_SAI_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-e2e-'))
  process.env.E2E_SAI_ROOT_OWNED = '1'
}
const ROOT = process.env.E2E_SAI_ROOT ?? ''
process.env.E2E_API = `http://127.0.0.1:${API_PORT}`

const server = (ui: string, api: string, model: string, root: string, extra: Record<string, string> = {}) => ({
  command: 'node e2e/serve.mjs',
  url: `http://127.0.0.1:${api}/v1/status`,
  reuseExistingServer: false,
  timeout: 180_000,
  stdout: process.env.E2E_VITE_LOG ? 'pipe' as const : 'ignore' as const,
  stderr: 'pipe' as const,
  env: {
    E2E_UI_PORT: ui,
    E2E_API_PORT: api,
    E2E_MODEL_PORT: model,
    SAI_AUTOSTART: 'isolated',
    SAI_ROOT: root,
    SAI_RUNTIME_PORT: api,
    VITE_SAI_API: `http://127.0.0.1:${api}`,
    SAI_ALLOWED_ORIGINS: `http://127.0.0.1:${ui}`,
    SAI_VITE_CACHE_DIR: path.join(root, 'vite-cache'),
    ...extra,
  },
})

const SCREENS = process.platform === 'linux'
const FAKETIME = '/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1'
if (SCREENS && !fs.existsSync(FAKETIME)) throw new Error(`The screenshot runtimes need libfaketime (${FAKETIME}): sudo apt install faketime`)
const fakeClock = { LD_PRELOAD: FAKETIME, FAKETIME: '@2026-11-01 09:00:00', FAKETIME_DONT_FAKE_MONOTONIC: '1', TZ: 'Asia/Taipei' }
const emoji = spawnSync('fc-match', ['-f', '%{family[0]}', 'emoji'], { encoding: 'utf8' }).stdout
if (SCREENS && emoji !== 'Noto Color Emoji') throw new Error(`The screenshot baselines need Noto Color Emoji for emoji, fc-match gives "${emoji}": sudo apt install fonts-noto-color-emoji`)
const screenServers = !SCREENS ? [] : (['empty', 'heavy'] as const).map((volume, i) => {
  const ports = [0, 1, 2].map((d) => String(Number(UI_PORT) + 10 * (i + 1) + d))
  const root = `${ROOT}-${volume}`
  process.env[`E2E_SCREENS_${volume.toUpperCase()}`] = `http://127.0.0.1:${ports[0]}`
  process.env[`E2E_SCREENS_${volume.toUpperCase()}_API`] = `http://127.0.0.1:${ports[1]}`
  return server(ports[0], ports[1], ports[2], root, { E2E_SCENARIO: volume === 'empty' ? 'empty' : '3m', E2E_VITE_MODE: 'prd', ...fakeClock })
})

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/warmup.ts',
  globalTeardown: './e2e/teardown.ts',
  workers: 1,
  timeout: 60_000,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  expect: {
    toHaveScreenshot: { animations: 'disabled', caret: 'hide', scale: 'css' },
  },
  snapshotPathTemplate: '{testDir}/__screenshots__/{platform}/{testFilePath}/{arg}{ext}',
  use: {
    baseURL: `http://127.0.0.1:${UI_PORT}`,
    channel: process.platform === 'win32' ? 'msedge' : undefined,
    viewport: { width: 1440, height: 900 },
    locale: 'zh-TW',
    timezoneId: 'Asia/Taipei',
    trace: 'retain-on-failure',
  },
  projects: [
    { name: 'flows', testIgnore: /screens\.spec\.ts/ },
    // Chromium switches text between LCD and grayscale smoothing as layers change; grayscale only keeps the pixels the same.
    ...(SCREENS ? [{ name: 'screens', testMatch: /screens\.spec\.ts/, use: { launchOptions: { args: ['--disable-lcd-text'] } } }] : []),
  ],
  webServer: [server(UI_PORT, API_PORT, MODEL_PORT, ROOT), ...screenServers],
})
