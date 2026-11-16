// `npm run start:dev` (alias `npm run dev`) and `npm run start:prd`: the owner's Sai.
// `start:prd` passes `--mode prd`, which turns developer mode off (src/lib/devMode.ts).
// This script is the explicit opt-in that lets
// vite start the real runtime (TEST-ISOLATION-002); any other way of running
// vite starts nothing. An SAI_AUTOSTART already in the environment wins.
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const vite = fileURLToPath(new URL('../node_modules/vite/bin/vite.js', import.meta.url))
const child = spawn(process.execPath, [vite, ...process.argv.slice(2)], {
  stdio: 'inherit',
  env: { ...process.env, SAI_AUTOSTART: process.env.SAI_AUTOSTART || 'real' },
})
child.on('exit', (code, signal) => process.exit(signal ? 1 : (code ?? 0)))
