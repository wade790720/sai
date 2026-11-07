export type MixKind = 'library' | 'personal' | 'web' | 'model'
export type MixPart = { kind: MixKind; count: number; share: number; percent: number }
export type SourceMix = { total: number; parts: MixPart[] }

const KINDS: readonly string[] = ['library', 'personal', 'web', 'model']

/** The runtime's source_mix of one answer, or null for a message saved before it existed. */
export function mixOf(raw: unknown): SourceMix | null {
  const m = raw as Partial<SourceMix> | null | undefined
  if (!m || !Array.isArray(m.parts)) return null
  const parts = m.parts.filter((p): p is MixPart => !!p && KINDS.includes(p.kind) && p.count > 0 && p.share > 0 && Number.isFinite(p.percent))
  return parts.length ? { total: Number(m.total) || 0, parts } : null
}

/** The questions the runtime kept for this answer; anything else is dropped. */
export function followUpsOf(raw: unknown): string[] {
  return Array.isArray(raw) ? raw.filter((q): q is string => typeof q === 'string' && q.trim().length > 0).slice(0, 3) : []
}

/** A follow-up click sends only its question, so it is offered only when the composer has nothing a send would carry. */
export function canAskFollowUp(c: {
  input: string
  reasoning: boolean
  contextStaged: boolean
  research: { armed: boolean }
  attachments: { chips: readonly unknown[]; delivery: unknown }
}): boolean {
  return !c.reasoning && !c.input.trim() && !c.contextStaged && !c.research.armed && !c.attachments.chips.length && !c.attachments.delivery
}
