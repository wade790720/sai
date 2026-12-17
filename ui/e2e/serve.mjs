import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { startFakeModel } from './fakeModel.mjs'

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/API_KEY|TOKEN|SECRET|PASSWORD/i.test(k)))
// The subscription is removed unless a verify run stands a fake Codex CLI in for it (VERIFY_CODEX=1).
env.SAI_CODEX_SUBSCRIPTION = env.E2E_FAKE_CODEX ? '1' : '0'
if (env.E2E_FAKE_CODEX) env.SAI_CODEX_BIN = env.E2E_FAKE_CODEX
env.SAI_LOCAL_BASE_URL = `http://127.0.0.1:${env.E2E_MODEL_PORT}/v1`
for (const k of ['HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy']) env[k] = 'http://127.0.0.1:9'
env.NO_PROXY = env.no_proxy = '127.0.0.1,localhost'
startFakeModel(env.E2E_MODEL_PORT)
const repo = fileURLToPath(new URL('../../', import.meta.url))
const ui = fileURLToPath(new URL('../', import.meta.url))

const python = env.E2E_PYTHON || 'python'
const bundle = spawnSync(python, ['scripts/build_docs_bundle.py'], { cwd: repo, env, stdio: 'inherit' })
if (bundle.status !== 0) process.exit(bundle.status ?? 1)

const fixtures = spawnSync(python, ['scripts/ui_fixtures.py', '--scenario', env.E2E_SCENARIO || '1m', '--root', env.SAI_ROOT, '--as-of', '2026-11-01T09:00:00+08:00'], {
  cwd: repo,
  env: { ...env, SAI_REQUIRE_ISOLATED_ROOT: '1', SAI_REAL_ROOT: repo },
  stdio: 'inherit',
})
if (fixtures.status !== 0) process.exit(fixtures.status ?? 1)
// Without it the runtime runs on built-in defaults, which declare no vision route.
if (env.E2E_MODELS_CONFIG) {
  fs.mkdirSync(path.join(env.SAI_ROOT, 'config'), { recursive: true })
  fs.copyFileSync(env.E2E_MODELS_CONFIG, path.join(env.SAI_ROOT, 'config', 'models.yaml'))
}
if (env.E2E_SAI_CONFIG) {
  fs.mkdirSync(path.join(env.SAI_ROOT, 'config'), { recursive: true })
  fs.copyFileSync(env.E2E_SAI_CONFIG, path.join(env.SAI_ROOT, 'config', 'sai.yaml'))
}

const vite = spawn(process.execPath, [fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url)), '--config', 'e2e/vite.e2e.config.mts', '--host', '127.0.0.1', '--port', env.E2E_UI_PORT, '--strictPort', ...(env.E2E_VITE_MODE ? ['--mode', env.E2E_VITE_MODE] : [])], {
  cwd: ui,
  env,
  stdio: 'inherit',
})
vite.on('exit', (code) => process.exit(code ?? 1))
for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => vite.kill(signal))
