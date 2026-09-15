/**
 * The single adapter between Sai's backend schemas and the UI
 * (PHASE2-FOUNDATION-001 Task E).
 *
 * Components render these view models and never reach into raw run_summary
 * shapes themselves. Backend names stay canonical on the wire; the
 * product-facing vocabulary lives here and nowhere else:
 *
 *   Personal Context    -> You
 *   Workspace Knowledge -> Knowledge
 *   Learned Experience  -> Past experience
 *   Runtime History     -> Trace
 *
 * Absence is never asserted: when a run's history is not COMPLETE, an empty
 * provenance list means "we cannot tell", not "nothing was used", and
 * `historyComplete` carries that distinction to the UI.
 */

export type ProvenanceGroupKey = 'you' | 'knowledge' | 'experience'

export interface ProvenanceItem {
  /** Stable-ish identifier for keying; not shown raw unless there is nothing better. */
  id: string
  label: string
  detail?: string
}

export interface ProvenanceGroup {
  key: ProvenanceGroupKey
  items: ProvenanceItem[]
}

export interface CognitiveRunView {
  runId: string
  /** ok | degraded | error | in_progress | unknown */
  status: string
  provider?: string
  model?: string
  groups: ProvenanceGroup[]
  totalUsed: number
  historyComplete: boolean
  historyIntegrity: string
  developmentFallback: boolean
}

function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : []
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' ? value : undefined
}

/** Personal Context arrives as bare item ids. */
function mapContext(summary: Record<string, unknown>): ProvenanceItem[] {
  const ids = asArray(summary.personal_context_used).filter(
    (v): v is string => typeof v === 'string',
  )
  const categories = asArray(summary.personal_context_categories).filter(
    (v): v is string => typeof v === 'string',
  )
  return ids.map((id, i) => ({
    id,
    label: categories[i] ? categories[i].toLowerCase() : 'context',
    detail: id,
  }))
}

/** Knowledge arrives as scope-safe structured refs (FOUNDATION-CORR-001 §9). */
function mapKnowledge(summary: Record<string, unknown>): ProvenanceItem[] {
  return asArray(summary.knowledge_used).map((raw, i) => {
    const ref = (raw ?? {}) as Record<string, unknown>
    const objectId = asString(ref.object_id) ?? `knowledge-${i}`
    const sourceId = asString(ref.source_id)
    return { id: `${asString(ref.bundle_id) ?? ''}:${objectId}`, label: sourceId ?? objectId, detail: objectId }
  })
}

/** Learned Experience arrives as {id, kind, status} refs (MVP-004 §17). */
function mapMemory(summary: Record<string, unknown>): ProvenanceItem[] {
  return asArray(summary.memory_used).map((raw, i) => {
    const ref = (raw ?? {}) as Record<string, unknown>
    const id = asString(ref.id) ?? `memory-${i}`
    const kind = asString(ref.kind) ?? 'MEMORY'
    const status = asString(ref.status)
    return { id, label: KIND_LABELS[kind] ?? kind.toLowerCase(), detail: status ?? undefined }
  })
}

/** CASE/PATTERN/PROCEDURE are engineering names; the user sees these. */
const KIND_LABELS: Record<string, string> = {
  CASE: 'experience',
  PATTERN: 'learning',
  PROCEDURE: 'how we work',
}

export function toCognitiveRunView(
  runId: string,
  summary: Record<string, unknown>,
): CognitiveRunView {
  const integrityRaw = (summary.history_integrity ?? {}) as Record<string, unknown>
  const historyIntegrity = asString(integrityRaw.status) ?? 'UNKNOWN'

  const groups: ProvenanceGroup[] = [
    { key: 'you', items: mapContext(summary) },
    { key: 'knowledge', items: mapKnowledge(summary) },
    { key: 'experience', items: mapMemory(summary) },
  ]

  return {
    runId,
    status: asString(summary.final_status) ?? 'unknown',
    provider: asString(summary.final_provider),
    model: asString(summary.final_model),
    groups,
    totalUsed: groups.reduce((n, g) => n + g.items.length, 0),
    historyComplete: historyIntegrity === 'COMPLETE',
    historyIntegrity,
    developmentFallback: summary.development_fallback === true,
  }
}

export interface CognitiveHomeView {
  workspaceId: string
  runtimeState: string
  pendingProposals: number
  recentLearning: number
  attentionCount: number
  activeThreadId?: string
}

export function toCognitiveHomeView(home: Record<string, unknown>): CognitiveHomeView {
  const num = (v: unknown) => (typeof v === 'number' ? v : 0)
  return {
    workspaceId: asString(home.workspace_id) ?? '',
    runtimeState: asString(home.runtime_state) ?? 'IDLE',
    pendingProposals: num(home.pending_proposals),
    recentLearning: num(home.recent_learning),
    attentionCount: num(home.attention_count),
    activeThreadId: asString(home.active_thread_id),
  }
}
