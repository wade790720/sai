import { spawn, spawnSync } from 'node:child_process'
import { once } from 'node:events'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { startFakeModel } from './fakeModel.mjs'
import { startResetServer } from './resetServer.mjs'

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/API_KEY|TOKEN|SECRET|PASSWORD/i.test(k)))
env.SAI_CODEX_SUBSCRIPTION = env.E2E_FAKE_CODEX ? '1' : '0'
if (env.E2E_FAKE_CODEX) env.SAI_CODEX_BIN = env.E2E_FAKE_CODEX
env.SAI_LOCAL_BASE_URL = `http://127.0.0.1:${env.E2E_MODEL_PORT}/v1`
for (const k of ['HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy']) env[k] = 'http://127.0.0.1:9'
env.NO_PROXY = env.no_proxy = '127.0.0.1,localhost'
startFakeModel(env.E2E_MODEL_PORT)
const repo = fileURLToPath(new URL('../../', import.meta.url))
const ui = fileURLToPath(new URL('../', import.meta.url))

// launch.mjs starts this file without a console, so on Windows a child without windowsHide opens a console window of its own.
const python = env.E2E_PYTHON || 'python'
const bundle = spawnSync(python, ['scripts/build_docs_bundle.py'], { cwd: repo, env, stdio: 'inherit', windowsHide: true })
if (bundle.status !== 0) process.exit(bundle.status ?? 1)

const fixtures = spawnSync(python, ['scripts/ui_fixtures.py', '--scenario', env.E2E_SCENARIO || '1m', '--root', env.SAI_ROOT, '--as-of', '2026-11-01T09:00:00+08:00'], {
  cwd: repo,
  env: { ...env, SAI_REQUIRE_ISOLATED_ROOT: '1', SAI_REAL_ROOT: repo },
  stdio: 'inherit',
  windowsHide: true,
})
if (fixtures.status !== 0) process.exit(fixtures.status ?? 1)
const models = path.join(env.SAI_ROOT, 'config', 'models.yaml')
fs.mkdirSync(path.dirname(models), { recursive: true })
if (env.E2E_MODELS_CONFIG) fs.copyFileSync(env.E2E_MODELS_CONFIG, models)
// The fake model is the only provider here, so library work must be allowed to use it.
else fs.writeFileSync(models, 'library_leaves_out: []\n')
if (env.E2E_SAI_CONFIG) {
  fs.copyFileSync(env.E2E_SAI_CONFIG, path.join(env.SAI_ROOT, 'config', 'sai.yaml'))
}
if (env.E2E_RESET_PORT) {
  await once(startResetServer({ port: env.E2E_RESET_PORT, python, repo, env }), 'listening')
  // The first runtime starts here too, so the reset server holds every runtime of the run.
  const first = await (await fetch(`http://127.0.0.1:${env.E2E_RESET_PORT}/`, { method: 'POST' })).json()
  if (!first.ok) { console.error(first.error); process.exit(1) }
  // On a full machine vite's look at the port can time out. A second runtime would then take the data in the middle of a reset.
  env.SAI_AUTOSTART = ''
}

const vite = spawn(process.execPath, [fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url)), '--config', 'e2e/vite.e2e.config.mts', '--host', '127.0.0.1', '--port', env.E2E_UI_PORT, '--strictPort', ...(env.E2E_VITE_MODE ? ['--mode', env.E2E_VITE_MODE] : [])], {
  cwd: ui,
  env,
  // The channel closes when this process ends in any way, and vite then ends as well (vite.e2e.config.mts).
  stdio: ['inherit', 'inherit', 'inherit', 'ipc'],
  windowsHide: true,
})
vite.on('exit', (code) => process.exit(code ?? 1))
for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => vite.kill(signal))
