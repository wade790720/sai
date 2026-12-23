// vite for the e2e run: the normal config, its own cacheDir (never ui/node_modules/.vite), and a dependency
// scan of every source file up front. Without the scan, the first lazy screen finds a new dependency,
// vite re-bundles and reloads the page, and a test in flight fails to load a module.
import base from '../vite.config.ts'

// serve.mjs holds the other end. A force-ended serve.mjs cannot stop vite itself, so vite would keep the port.
process.once('disconnect', () => process.exit())

export default async (env: unknown) => {
  const config = (await (base as (e: unknown) => Promise<Record<string, unknown>>)(env))
  return {
    ...config,
    cacheDir: process.env.SAI_VITE_CACHE_DIR,
    optimizeDeps: { entries: ['index.html', 'src/**/*.{ts,tsx}', '!src/**/*.test.{ts,tsx}', '!src/test/**'] },
  }
}
