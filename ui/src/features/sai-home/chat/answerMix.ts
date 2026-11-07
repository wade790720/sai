export type MixKind = 'library' | 'personal' | 'web' | 'model'
export type MixPart = { kind: MixKind; count: number; share: number }
export type SourceMix = { total: number; parts: MixPart[] }

const KINDS: readonly string[] = ['library', 'personal', 'web', 'model']

/** The runtime's source_mix of one answer, or null for a message saved before it existed. */
export function mixOf(raw: unknown): SourceMix | null {
  const m = raw as Partial<SourceMix> | null | undefined
  if (!m || !Array.isArray(m.parts)) return null
  const parts = m.parts.filter((p): p is MixPart => !!p && KINDS.includes(p.kind) && p.count > 0 && p.share > 0)
  return parts.length ? { total: Number(m.total) || 0, parts } : null
}

/** The questions the runtime kept for this answer; anything else is dropped. */
export function followUpsOf(raw: unknown): string[] {
  return Array.isArray(raw) ? raw.filter((q): q is string => typeof q === 'string' && q.trim().length > 0).slice(0, 3) : []
}
