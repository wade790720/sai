import {
  runtimeSandboxAction,
  runtimeSandboxIdentity,
  runtimeSandboxStatus,
  sandboxPort,
  setSandboxPort,
  type SandboxStatus,
} from '../../../lib/runtimeApi'
import { HOME_NEXT_PATH } from '../paths'
import { clearTour } from '../tour/machine'

/** Sandbox mode (ADR-069): the UI talks to the sandbox runtime. It only changes with a page reload. */
export const inSandbox = () => sandboxPort() !== null

const WAIT_MS = 20_000

/**
 * True only when the listener on the port is the sandbox the person's runtime started:
 * it says sandbox + workspace.sandbox, and its instance id matches the person's runtime's status.
 * Any other program on that port is never used.
 */
export async function sandboxMatches(port: number, status: SandboxStatus): Promise<boolean> {
  if (!status.running || status.port !== port || !status.instance_id) return false
  const id = await runtimeSandboxIdentity(port).catch(() => null)
  return id?.sandbox === true && id.workspace_id === 'workspace.sandbox' && id.instance_id === status.instance_id
}

/** On app start in sandbox mode: keep sandbox mode only when the sandbox is still the one we started. Drops it otherwise. */
export async function confirmSandboxOnStart(): Promise<boolean> {
  const port = sandboxPort()
  if (port === null) return true
  const status = await runtimeSandboxStatus().catch(() => null)
  if (status && (await sandboxMatches(port, status))) return true
  setSandboxPort(null)
  return false
}

/** Start (or reset) the sandbox, wait until it answers, then reload Home on it. Throws when it does not come up. */
export async function enterSandbox(action: 'start' | 'reset' = 'start'): Promise<void> {
  await runtimeSandboxAction(action)
  const until = Date.now() + WAIT_MS
  for (;;) {
    const s = await runtimeSandboxStatus().catch(() => null)
    if (s?.running && s.port) {
      if (!(await sandboxMatches(s.port, s))) throw new Error('sandbox_identity_mismatch')
      if (action === 'reset') clearTour()
      setSandboxPort(s.port)
      window.location.assign(HOME_NEXT_PATH)
      return
    }
    if (Date.now() > until) throw new Error('sandbox_not_running')
    await new Promise((r) => window.setTimeout(r, 500))
  }
}

/** Back to the person's own runtime. The sandbox process is stopped best-effort; the switch waits at most 1.5 s for it. */
export async function exitSandbox(): Promise<void> {
  const stop = runtimeSandboxAction('stop').catch(() => undefined)
  await Promise.race([stop, new Promise((r) => window.setTimeout(r, 1500))])
  setSandboxPort(null)
  window.location.assign(HOME_NEXT_PATH)
}
