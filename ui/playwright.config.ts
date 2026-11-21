import { defineConfig } from '@playwright/test'
import { spawnSync } from 'node:child_process'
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
const MODEL_PORT = process.env.E2E_MODEL_PORT ??= '18812' // e2e/fakeModel.mjs, the MOCK model
// A root the config makes is deleted by e2e/teardown.ts; one from the shell is left alone. `--list` starts nothing, so it makes none.
if (!process.env.E2E_SAI_ROOT && !process.argv.includes('--list')) {
  process.env.E2E_SAI_ROOT = fs.mkdtempSync(path.join(os.tmpdir(), 'sai-e2e-'))
  process.env.E2E_SAI_ROOT_OWNED = '1'
}
const ROOT = process.env.E2E_SAI_ROOT ?? ''
process.env.E2E_API = `http://127.0.0.1:${API_PORT}`

/** One isolated runtime behind its own vite: the ports, its scratch root and the extra settings. */
const server = (ui: string, api: string, model: string, root: string, extra: Record<string, string> = {}) => ({
  command: 'node e2e/serve.mjs',
  // Ready when the runtime vite started answers, not just vite.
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

// Screenshot baselines are rendered on sai-wsl and stored for Linux only; other systems run the flows alone.
// The screens get two more runtimes with their own data (none, and 3 months), in production mode (what a person sees).
const SCREENS = process.platform === 'linux'
// Their runtimes' clock starts at the fixtures' as-of time, so "this week" and the times stamped at start match on every run.
const FAKETIME = '/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1'
if (SCREENS && !fs.existsSync(FAKETIME)) throw new Error(`The screenshot runtimes need libfaketime (${FAKETIME}): sudo apt install faketime`)
const fakeClock = { LD_PRELOAD: FAKETIME, FAKETIME: '@2026-11-01 09:00:00', FAKETIME_DONT_FAKE_MONOTONIC: '1', TZ: 'Asia/Taipei' }
// Google Fonts is blocked for the screens, so the text is drawn in the runner's fallback fonts. Another font set moves every glyph.
const FONTS = { 'sans-serif:lang=zh-tw': 'WenQuanYi Zen Hei', 'sans-serif': 'DejaVu Sans', emoji: 'Noto Color Emoji' }
for (const [pattern, family] of SCREENS ? Object.entries(FONTS) : []) {
  const got = spawnSync('fc-match', ['-f', '%{family[0]}', pattern], { encoding: 'utf8' }).stdout
  if (got !== family) throw new Error(`The screenshot baselines need ${family} for ${pattern}, fc-match gives "${got}": sudo apt install fonts-wqy-zenhei fonts-dejavu-core fonts-noto-color-emoji, and no other CJK or sans font`)
}
// Each runner's flows take UI_PORT..+2 (ci.yml: sai-wsl 18810, sai-wsl-2 18860); its screens take +10..+12 and +20..+22,
// so the blocks are 18810-32 and 18860-82 and two jobs at once never share a port.
const screenServers = !SCREENS ? [] : (['empty', 'heavy'] as const).map((volume, i) => {
  const ports = [0, 1, 2].map((d) => String(Number(UI_PORT) + 10 * (i + 1) + d))
  const root = `${ROOT}-${volume}` // a sibling of ROOT, deleted with it by e2e/teardown.ts
  process.env[`E2E_SCREENS_${volume.toUpperCase()}`] = `http://127.0.0.1:${ports[0]}`
  return server(ports[0], ports[1], ports[2], root, { E2E_SCENARIO: volume === 'empty' ? 'empty' : '3m', E2E_VITE_MODE: 'prd', ...fakeClock })
})

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/warmup.ts',
  globalTeardown: './e2e/teardown.ts',
  // One isolated runtime, one conversation session: tests must not interleave turns.
  workers: 1,
  timeout: 60_000,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  expect: {
    // e2e/screens.spec.ts: no animation, no caret, one OS per baseline set (linux). Update them on sai-wsl as ghrunner (ui/README.md).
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
  projects: [
    { name: 'flows', testIgnore: /screens\.spec\.ts/ },
    // Chromium switches text between LCD and grayscale smoothing as layers change; grayscale only keeps the pixels the same.
    ...(SCREENS ? [{ name: 'screens', testMatch: /screens\.spec\.ts/, use: { launchOptions: { args: ['--disable-lcd-text'] } } }] : []),
  ],
  webServer: [server(UI_PORT, API_PORT, MODEL_PORT, ROOT), ...screenServers],
})
