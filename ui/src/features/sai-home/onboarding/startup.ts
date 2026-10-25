/** A dev server may start the person's runtime (TEST-ISOLATION-002); the old AppShell asks on mount, V4 asks here. */
export type EnsureDeps = {
  dev: boolean
  sandbox: boolean
  status: () => Promise<unknown>
  ensure: () => Promise<unknown>
  wait: (ms: number) => Promise<void>
  /** Python needs a few seconds to bind after a spawn. */
  waitMs?: number
  stepMs?: number
}

/**
 * Called once, after the first status check failed. Dev only, never in the sandbox:
 * one GET /__sai/ensure (never retried), then a bounded wait for /v1/status. True when Sai answered.
 */
export async function ensureThenStatus(d: EnsureDeps): Promise<boolean> {
  if (!d.dev || d.sandbox) return false
  try {
    await d.ensure()
  } catch {
    return false // no /__sai on this server: stay quiet
  }
  const steps = Math.ceil((d.waitMs ?? 20_000) / (d.stepMs ?? 1_000))
  for (let i = 0; i < steps; i++) {
    try {
      await d.status()
      return true
    } catch {
      await d.wait(d.stepMs ?? 1_000)
    }
  }
  return false
}

export const ensureRuntime = async () => {
  const res = await fetch('/__sai/ensure')
  if (!res.ok) throw new Error(`ensure ${res.status}`)
  return res.json()
}
