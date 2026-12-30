/*
 * PHASE2-FOUNDATION-001 Task E: when a run's history is not COMPLETE, an empty
 * provenance list means "we cannot tell", not "nothing was used", and
 * `historyComplete` carries that distinction to the UI.
 */

export type ProvenanceGroupKey = 'you' | 'knowledge'

export interface ProvenanceGroup {
  key: ProvenanceGroupKey
  /** One entry per thing used: the category of an item about the person, the source id of a passage, or null. */
  used: (string | null)[]
  /** Beside `used`: what an item about the person is called now, or null when it was taken away since. */
  titles?: (string | null)[]
}

export interface CognitiveRunView {
  provider?: string
  model?: string
  /** The answer was written on this computer. Missing in a run recorded before the runtime kept it. */
  local?: boolean
  groups: ProvenanceGroup[]
  historyComplete: boolean
  developmentFallback: boolean
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

export function toCognitiveRunView(summary: Record<string, unknown>): CognitiveRunView {
  const integrity = (summary.history_integrity ?? {}) as Record<string, unknown>
  const categories = asArray(summary.personal_context_categories)

  return {
    provider: asString(summary.final_provider),
    model: asString(summary.final_model),
    local: summary.final_local === true,
    groups: [
      {
        key: 'you',
        used: asArray(summary.personal_context_used).map((_, i) => asString(categories[i]) ?? null),
        titles: asArray(summary.personal_context_titles).map((title) => asString(title) ?? null),
      },
      {
        key: 'knowledge',
        used: asArray(summary.knowledge_used).map((ref) => asString(((ref ?? {}) as Record<string, unknown>).source_id) ?? null),
      },
    ],
    historyComplete: integrity.status === 'COMPLETE',
    developmentFallback: summary.development_fallback === true,
  }
}
