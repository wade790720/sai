// The config for the scenario launches (.claude/launch.json): the normal config with its own cacheDir,
// so a scenario vite never writes into the Owner's ui/node_modules/.vite. SAI_VITE_CACHE_DIR names the folder.
import base from './vite.config.ts'

const cacheDir = process.env.SAI_VITE_CACHE_DIR
if (!cacheDir) throw new Error('SAI_VITE_CACHE_DIR is not set')

export default async (env: unknown) => ({
  ...((await (base as (e: unknown) => unknown)(env)) as object),
  cacheDir,
})
