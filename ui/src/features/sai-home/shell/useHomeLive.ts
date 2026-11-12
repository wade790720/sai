import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  runtimeEvents,
  runtimeHomeState,
  runtimeListThreads,
  runtimeOutcomes,
  runtimeProposals,
  runtimeProviders,
  runtimeSkills,
  runtimeUniverse,
  runtimeWorldGraph,
  type AdjustmentProposal,
  type ConversationThread,
  type GrowthOutcome,
  type KnowledgeCandidate,
  type RuntimeEvent,
  type SelfItemView,
  type SkillSummary,
} from '../../../lib/runtimeApi'
import { currentOutcomes } from '../growth/model'

export type PartId = 'knowledge' | 'sources' | 'memory' | 'experience' | 'projects' | 'skills'

/** One line of Recent activity. `key` is a saiShell `activity.*` string; `count` fills its {{count}}. */
export interface HomeEvent { id: string; key: string; part: PartId; at: string; count?: number }

export interface HomeLive {
  knowledge: KnowledgeCandidate[]
  threads: ConversationThread[]
  selfItems: SelfItemView[]
  events: HomeEvent[]
  /** One per event that arrived while the page was open; removed after it plays. */
  pulses: { id: string; part: PartId }[]
  model: { provider: string; model: string } | null
  /** Experience (M6a): current Outcomes, and non-rejected Pattern records from /v1/home `recent_learning`. */
  outcomes: { runs: GrowthOutcome[]; reflections: GrowthOutcome[] }
  patterns: number
  /** Skills (M6b): every skill that is not deleted. */
  skills: SkillSummary[]
  /** HOME-PROPOSALS-BADGE: Adjustment Proposals still waiting for the person (status PROPOSED). */
  proposals: number
}

const EVENT_TEXT: Record<string, { key: string; part: PartId }> = {
  'core.run.completed': { key: 'activity.answered', part: 'sources' },
  'core.run.failed': { key: 'activity.failed', part: 'sources' },
  'source.read.completed': { key: 'activity.readLink', part: 'sources' },
  'source.extract.completed': { key: 'activity.readFile', part: 'sources' },
  'image.extract.completed': { key: 'activity.readImage', part: 'sources' },
  'research.search.completed': { key: 'activity.searched', part: 'sources' },
  'research.completed': { key: 'activity.researched', part: 'knowledge' },
  // ACTIVITY-REAL-EVENTS: facts outside a chat run (sai/runtime/events.py). Each carries a count at most.
  'growth.candidates.created': { key: 'activity.grew', part: 'knowledge' },
  'growth.domain.formed': { key: 'activity.domainFormed', part: 'knowledge' },
  'highlight.saved': { key: 'activity.highlighted', part: 'knowledge' },
  'daily.plan.confirmed': { key: 'activity.planConfirmed', part: 'experience' },
  'daily.review.saved': { key: 'activity.reviewed', part: 'experience' },
  'skill.used': { key: 'activity.skillUsed', part: 'skills' },
}

/** Unknown event types are dropped: Recent activity never shows a raw event name. */
export function describeEvents(events: RuntimeEvent[]): HomeEvent[] {
  return events
    .filter((e) => EVENT_TEXT[e.event_type])
    .sort((a, b) => b.timestamp.localeCompare(a.timestamp) || b.sequence - a.sequence)
    .map((e) => {
      const count = Number(e.safe_metadata?.count)
      return { id: e.event_id, at: e.timestamp, ...EVENT_TEXT[e.event_type], ...(Number.isFinite(count) && count > 0 ? { count } : {}) }
    })
}

/** Growth-event records are not Knowledge (same rule as PersonalUniversePanel). A claim is a ClaimStore row, never a universe candidate. */
export function isKnowledge(c: KnowledgeCandidate): boolean {
  if (c.kind === 'CLAIM') return false
  if (c.governable === false || c.status === 'REJECTED' || c.status === 'MERGED') return false
  if (c.metadata && c.metadata.merged_into) return false
  if (c.kind === 'REINFORCEMENT' || c.kind === 'GALAXY_PROMOTION') return false
  if (c.kind === 'EVIDENCE' && String((c.payload || {}).stance || '').toUpperCase() === 'CHALLENGES') return false
  const title = (c.display_title || c.title || '').toLowerCase()
  return !title.startsWith('reinforced:') && !title.startsWith('challenged:')
}

/**
 * A Self item the person stands behind: declared by them, or a guess they confirmed
 * and whose confirmation still holds. Everything else is still Sai's guess.
 */
export const isSettled = (s: SelfItemView) => s.lifecycle === 'CONFIRMED' && !s.needs_reconfirmation

export function splitSelf(items: SelfItemView[]): { settled: SelfItemView[]; guesses: SelfItemView[] } {
  return { settled: items.filter(isSettled), guesses: items.filter((s) => !isSettled(s)) }
}

/** PROJECT-LIFECYCLE: a project the person has not touched for this long leaves the orb. */
export const PROJECT_ACTIVE_DAYS = 30

/** Projects touched in the last 30 days stay on the orb; the rest fold into one "+N archived" item. No timestamp (an older runtime) counts as touched. */
export function splitProjects(items: SelfItemView[], now: number): { active: SelfItemView[]; stale: SelfItemView[] } {
  const cutoff = now - PROJECT_ACTIVE_DAYS * 86_400_000
  const fresh = (s: SelfItemView) => { const t = Date.parse(s.updated_at ?? ''); return !Number.isFinite(t) || t >= cutoff }
  return { active: items.filter(fresh), stale: items.filter((s) => !fresh(s)) }
}

const POLL_MS = 15000

/**
 * Real runtime data for the orbit. Every failure is silent: the page has its
 * own startup gate, and a part with no data shows its empty state.
 */
/** The proposals the person has not decided yet. */
export const pendingProposals = (list: AdjustmentProposal[]) => list.filter((p) => p.status === 'PROPOSED').length

export function useHomeLive(): HomeLive & { reload: () => void } {
  const [live, setLive] = useState<HomeLive>({ knowledge: [], threads: [], selfItems: [], events: [], pulses: [], model: null, outcomes: { runs: [], reflections: [] }, patterns: 0, skills: [], proposals: 0 })
  const seen = useRef<Set<string> | null>(null)

  const loadCounts = useCallback(() => {
    void runtimeUniverse().then((u) => setLive((l) => ({ ...l, knowledge: u.candidates.filter(isKnowledge) }))).catch(() => undefined)
    // shortcut: counts at most 100 conversations; page through when the orbit shows exact totals.
    void runtimeListThreads(100).then((threads) => setLive((l) => ({ ...l, threads }))).catch(() => undefined)
    void runtimeWorldGraph()
      .then((g) => setLive((l) => ({ ...l, selfItems: g.self_items.filter((s) => s.lifecycle !== 'REJECTED') })))
      .catch(() => undefined)
    // shortcut: the newest 100 Outcomes only; page through when Experience shows exact totals.
    void runtimeOutcomes(100).then((o) => setLive((l) => ({ ...l, outcomes: currentOutcomes(o) }))).catch(() => undefined)
    void runtimeHomeState().then((h) => setLive((l) => ({ ...l, patterns: Number(h.recent_learning) || 0 }))).catch(() => undefined)
    void runtimeSkills().then((skills) => setLive((l) => ({ ...l, skills }))).catch(() => undefined)
    // shortcut: counts the newest 200 proposals only; ask /v1/proposals?status=PROPOSED when more pile up.
    void runtimeProposals(200).then((p) => setLive((l) => ({ ...l, proposals: pendingProposals(p) }))).catch(() => undefined)
  }, [])

  useEffect(() => {
    let alive = true
    const timers: number[] = []
    loadCounts()
    void runtimeProviders()
      .then((cc) => {
        const route = cc.active ?? cc.next_route
        if (!alive || !route) return
        const card = cc.providers.find((p) => p.id === route.provider)
        setLive((l) => ({ ...l, model: { provider: card?.label ?? route.provider, model: route.model } }))
      })
      .catch(() => undefined)

    const poll = () => {
      void runtimeEvents(40)
        .then((raw) => {
          if (!alive) return
          const events = describeEvents(raw)
          const first = seen.current === null
          const fresh = first ? [] : events.filter((e) => !seen.current!.has(e.id))
          seen.current = new Set(events.map((e) => e.id))
          setLive((l) => ({ ...l, events, pulses: [...l.pulses, ...fresh.map((e) => ({ id: e.id, part: e.part }))] }))
          if (fresh.length === 0) return
          loadCounts()
          timers.push(window.setTimeout(() => {
            if (alive) setLive((l) => ({ ...l, pulses: l.pulses.filter((p) => !fresh.some((e) => e.id === p.id)) }))
          }, 1500))
        })
        .catch(() => undefined)
    }
    poll()
    const id = window.setInterval(poll, POLL_MS)
    return () => {
      alive = false
      window.clearInterval(id)
      timers.forEach((t) => window.clearTimeout(t))
    }
  }, [loadCounts])

  return useMemo(() => ({ ...live, reload: loadCounts }), [live, loadCounts])
}
