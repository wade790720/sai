import type { RuntimeTrace } from '../runtime/runtimeTrace'

/** Labels describe observed evidence, not the Core's rendering parameters. */
export function presenceLabel({ pending, phase, delivery, error, inspecting, latestRunId, trace }: {
  pending: boolean
  phase: number
  delivery: { kind: string } | null
  error: boolean
  inspecting: boolean
  latestRunId?: string | null
  trace: RuntimeTrace | null
}): string | undefined {
  if (pending && phase === -2) return 'presence.failed'
  if (pending && phase < 0) return 'input.sending'
  if (pending) return undefined
  if (delivery || error) return 'presence.error'
  if (inspecting) return undefined
  if (!latestRunId) return undefined
  if (!trace || trace.runId !== latestRunId) return 'presence.unknown'
  if (trace.answer === 'failed') return 'presence.failed'
  return trace.answer === 'succeeded' || trace.answer === 'degraded' ? 'presence.answered' : 'presence.unknown'
}
