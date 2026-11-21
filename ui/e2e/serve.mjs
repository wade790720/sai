// Playwright's webServer: write the test data into the scratch SAI_ROOT, then start vite with
// SAI_AUTOSTART=isolated, which starts the runtime on E2E_API_PORT (never :8787).
// playwright.config.ts sets every variable read here.
import { spawn, spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { startFakeModel } from './fakeModel.mjs'

// No key from the shell reaches the runtime (a TYPESAFE_API_KEY or OPENAI_API_KEY there would reach
// the network). The runtime's local model is the MOCK server below, never Ollama or a cloud model.
const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/API_KEY|TOKEN|SECRET|PASSWORD/i.test(k)))
// The ChatGPT subscription logs in through ~/.codex, not an env key; =1 would put the real codex CLI first.
env.SAI_CODEX_SUBSCRIPTION = '0'
env.SAI_LOCAL_BASE_URL = `http://127.0.0.1:${env.E2E_MODEL_PORT}/v1`
// Anything that still tries the internet (a provider check with the test key) goes to a closed port.
for (const k of ['HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy']) env[k] = 'http://127.0.0.1:9'
env.NO_PROXY = env.no_proxy = '127.0.0.1,localhost'
startFakeModel(env.E2E_MODEL_PORT)
const repo = fileURLToPath(new URL('../../', import.meta.url))
const ui = fileURLToPath(new URL('../', import.meta.url))

const python = env.E2E_PYTHON || 'python'
// The app imports the generated docs bundle; without it vite shows an error overlay over every page.
const bundle = spawnSync(python, ['scripts/build_docs_bundle.py'], { cwd: repo, env, stdio: 'inherit' })
if (bundle.status !== 0) process.exit(bundle.status ?? 1)

// A fixed as-of day, so the data is the same on every run.
const fixtures = spawnSync(python, ['scripts/ui_fixtures.py', '--scenario', env.E2E_SCENARIO || '1m', '--root', env.SAI_ROOT, '--as-of', '2026-11-01T09:00:00+08:00'], {
  cwd: repo,
  env: { ...env, SAI_REQUIRE_ISOLATED_ROOT: '1', SAI_REAL_ROOT: repo },
  stdio: 'inherit',
})
if (fixtures.status !== 0) process.exit(fixtures.status ?? 1)

const vite = spawn(process.execPath, [fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url)), '--config', 'e2e/vite.e2e.config.mts', '--host', '127.0.0.1', '--port', env.E2E_UI_PORT, '--strictPort', ...(env.E2E_VITE_MODE ? ['--mode', env.E2E_VITE_MODE] : [])], {
  cwd: ui,
  env,
  stdio: 'inherit',
})
vite.on('exit', (code) => process.exit(code ?? 1))
for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => vite.kill(signal))
