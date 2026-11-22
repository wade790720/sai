/**
 * WORLD-UI-003: one turn's observable execution facts, projected from the
 * run's RuntimeEvents (RUNTIME-003) and its CognitionJob (WORLD-001E.2).
 * Never reads a prompt, an answer, model reasoning or the text of any
 * context item. A step exists only if an event or job phase proves it, and
 * an unrecorded field stays undefined. Pure, so replay re-derives the trace.
 */

export type StepStatus = 'unknown' | 'pending' | 'active' | 'succeeded' | 'failed' | 'skipped'
export type Lane = 'answer' | 'context' | 'background'

export interface TraceStep {
  module: string
  lane: Lane
  status: StepStatus
  count?: number
  detail?: string
  code?: string
  ms?: number
  sequence?: number
}

export interface ModelAttempt {
  provider: string
  model?: string
  ok: boolean | null
  started?: boolean
  errorCode?: string
  ms?: number
}

export type AnswerStatus = 'unknown' | 'running' | 'succeeded' | 'degraded' | 'failed'
export type BackgroundStatus = 'unknown' | 'none' | 'queued' | 'running' | 'succeeded' | 'failed'

export interface ContextCounts {
  personal?: number
  knowledge?: number
  sources?: number
  memory?: number
  conversation?: number
}

export interface WorldChanges {
  knowledge?: number
  selfItems?: number
  signals?: number
  domains?: number
  placements?: number
}

export interface RuntimeTrace {
  runId: string
  answer: AnswerStatus
  answerMs?: number
  steps: TraceStep[]
  attempts: ModelAttempt[]
  final?: { provider: string; model?: string }
  fellBack: boolean
  background: BackgroundStatus
  changes: WorldChanges
  backgroundMs?: number
  inputCounts?: ContextCounts
}

export interface EventLike {
  run_id: string
  event_type: string
  status?: string | null
  sequence: number
  safe_metadata?: Record<string, unknown> | null
}

export interface JobLike {
  status: string
  current_phase?: string | null
  phases?: Record<string, { status: string; summary: Record<string, unknown> | null } | undefined>
  elapsed_ms?: Record<string, number> | null
}

const RESEARCH_TERMINAL: Record<string, string> = {
  'research.completed': 'COMPLETED',
  'research.partial': 'PARTIAL',
  'research.cancelled': 'CANCELLED',
  'research.timed_out': 'TIMED_OUT',
  'research.failed': 'FAILED',
}

const PHASES: [phase: string, module: string][] = [
  ['growth', 'growth'],
  ['world', 'world'],
  ['domain_formation', 'domain'],
]

const len = (v: unknown): number | undefined => (Array.isArray(v) ? v.length : undefined)
const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined)
const str = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined)

export function projectTrace(runId: string, events: readonly EventLike[], job?: JobLike | null, answerSettled = false): RuntimeTrace {
  const evs = events.filter((e) => e.run_id === runId).slice().sort((a, b) => a.sequence - b.sequence)
  const has = (type: string) => evs.find((e) => e.event_type === type)
  const md = (e: EventLike | undefined) => (e?.safe_metadata ?? {}) as Record<string, unknown>

  const steps: TraceStep[] = []
  const done = has('core.run.completed')
  const failed = has('core.run.failed')

  if (has('core.request.received')) steps.push({ module: 'request', lane: 'answer', status: 'succeeded' })

  const cap = has('core.capability.selected')
  if (cap) steps.push({ module: 'capability', lane: 'answer', status: 'succeeded', detail: str(md(cap).capability) })

  // RUNTIME-CHAT-002, RUNTIME-CHAT-003B, LIVING-004D: link reads, attachment
  // extractions and research fetches share this module. A merely mentioned
  // link or a cached snapshot emits no event, so it lights nothing.
  const readStarts = evs.filter((e) => ['source.read.started', 'source.extract.started', 'image.extract.started', 'research.source.acquire.started'].includes(e.event_type))
  if (readStarts.length) {
    const ends = evs.filter((e) => ['source.read.completed', 'source.read.failed', 'source.extract.completed', 'source.extract.failed', 'image.extract.completed', 'image.extract.failed', 'research.source.acquire.completed', 'research.source.acquire.failed'].includes(e.event_type))
    const full = ends.filter((e) => md(e).read_status === 'READ' || e.event_type === 'source.extract.completed' || e.event_type === 'image.extract.completed')
    const last = ends[ends.length - 1]
    steps.push({
      module: 'read',
      lane: 'context',
      status: ends.length < readStarts.length ? 'active' : full.length ? 'succeeded' : 'failed',
      count: full.length,
      detail: [...new Set(ends.map((e) => str(md(e).host)?.replace(/^www\./, '') ?? str(md(e).kind)).filter(Boolean))].join(' · ') || undefined,
      code: full.length ? 'READ' : last ? str(md(last).read_status) === 'METADATA_ONLY' ? 'METADATA_ONLY' : str(md(last).failure_code) : undefined,
      ms: ends.reduce((a, e) => a + (num(md(e).elapsed_ms) ?? 0), 0) || undefined,
    })
  }

  if (has('research.started')) {
    const term = evs.find((e) => RESEARCH_TERMINAL[e.event_type])
    const stage = term
      ? RESEARCH_TERMINAL[term.event_type]
      : has('research.synthesis.started')
        ? 'SYNTHESIZING'
        : has('research.ledger.completed')
          ? 'ASSESSED'
          : has('research.evidence.started')
            ? 'ASSESSING'
            : evs.some((e) => e.event_type.startsWith('research.source.acquire.'))
              ? 'ACQUIRING'
              : evs.some((e) => e.event_type === 'research.search.completed' || e.event_type === 'research.search.failed')
                ? 'SEARCHING'
                : has('research.plan.completed')
                  ? 'PLANNED'
                  : 'PLANNING'
    const acquired = evs.filter((e) => e.event_type === 'research.source.acquire.completed' && md(e).read_status === 'READ').length
    const status: StepStatus = !term
      ? failed
        ? 'failed'
        : 'active'
      : stage === 'COMPLETED' || stage === 'PARTIAL'
        ? 'succeeded'
        : stage === 'CANCELLED'
          ? 'skipped'
          : 'failed'
    steps.push({ module: 'research', lane: 'answer', status, code: stage, count: acquired,
      detail: num(md(has('research.ledger.completed')).claims) !== undefined ? String(num(md(has('research.ledger.completed')).claims)) : undefined })
  }
  const sent = evs.filter((e) => e.event_type === 'research.search.completed' || e.event_type === 'research.search.failed')
  if (sent.length) {
    steps.push({
      module: 'search',
      lane: 'context',
      status: sent.some((e) => e.event_type === 'research.search.completed') ? 'succeeded' : 'failed',
      count: sent.length,
      detail: str(md(sent[0]).provider),
      code: sent.some((e) => md(e).reason === 'ABANDONED') ? 'ABANDONED' : undefined,
    })
  }

  const ctx = has('core.context.assembled')
  let contextCounts: ContextCounts | undefined
  if (ctx) {
    const m = md(ctx)
    contextCounts = {
      personal: len(m.personal_context_ids), knowledge: len(m.knowledge_used),
      sources: len(m.knowledge_sources_used), memory: len(m.memory_used),
      conversation: num(m.recent_turn_count),
    }
    steps.push({ module: 'context', lane: 'answer', status: 'succeeded' })
    const branches: [string, number | undefined][] = [
      ['personal', len(m.personal_context_ids)],
      ['knowledge', len(m.knowledge_used)],
      ['sources', len(m.knowledge_sources_used)],
      ['memory', len(m.memory_used)],
      ['conversation', num(m.recent_turn_count)],
    ]
    for (const [module, count] of branches) {
      if (count && count > 0) steps.push({ module, lane: 'context', status: 'succeeded', count })
    }
  }

  if (has('model.routing.started')) steps.push({ module: 'router', lane: 'answer', status: 'succeeded' })

  const attempts: ModelAttempt[] = []
  for (const e of evs) {
    const m = md(e)
    const provider = str(m.provider)
    if (!provider) continue
    if (e.event_type === 'model.provider.selected') {
      attempts.push({ provider, model: str(m.model), ok: null })
    } else if (e.event_type === 'model.request.started') {
      const a = [...attempts].reverse().find((x) => x.provider === provider && x.ok === null)
      if (a) a.started = true
    } else if (e.event_type === 'model.request.completed' || e.event_type === 'model.request.failed') {
      const a = [...attempts].reverse().find((x) => x.provider === provider && x.ok === null)
      if (!a) continue
      a.ok = e.event_type === 'model.request.completed'
      a.ms = num(m.latency_ms)
      if (!a.ok) a.errorCode = str(m.error_code)
      a.model = a.model ?? str(m.model)
    }
  }
  const winner = attempts.find((a) => a.ok === true)
  const final = winner ? { provider: winner.provider, model: winner.model } : undefined
  const fellBack = Boolean(winner) && attempts.indexOf(winner!) > 0 && attempts.some((a) => a.ok === false)
  if (attempts.length) {
    const inFlight = attempts.some((a) => a.ok === null && a.started)
    const selected = attempts.some((a) => a.ok === null)
    steps.push({
      module: 'model',
      lane: 'answer',
      status: winner ? 'succeeded' : inFlight ? 'active' : selected ? 'pending' : 'failed',
      detail: winner ? [winner.provider, winner.model].filter(Boolean).join(' · ') : undefined,
      ms: winner?.ms,
    })
  }

  const respDone = has('core.response.completed')
  if (respDone) steps.push({ module: 'response', lane: 'answer', status: 'succeeded' })
  else if (has('core.response.started')) steps.push({ module: 'response', lane: 'answer', status: 'active' })

  let answer: AnswerStatus = steps.length && !answerSettled ? 'running' : 'unknown'
  if (failed) answer = 'failed'
  else if (done) answer = done.status === 'degraded' || md(done).degraded === true ? 'degraded' : 'succeeded'
  if (failed || done || answerSettled) {
    for (const s of steps) if (s.status === 'active' || s.status === 'pending') s.status = 'unknown'
  }

  const firstEvent = (s: TraceStep): EventLike | undefined => {
    switch (s.module) {
      case 'request': return has('core.request.received')
      case 'capability': return cap
      case 'read': return readStarts[0]
      case 'research': return has('research.started')
      case 'search': return sent[0]
      case 'router': return has('model.routing.started')
      case 'model': return has('model.provider.selected')
      case 'response': return has('core.response.started') ?? respDone
      default: return ctx
    }
  }
  for (const step of steps) step.sequence = firstEvent(step)?.sequence
  steps.sort((a, b) => (a.sequence ?? Infinity) - (b.sequence ?? Infinity))

  const changes: WorldChanges = {}
  let background: BackgroundStatus = 'none'
  let backgroundMs: number | undefined
  if (job) {
    background =
      job.status === 'SUCCEEDED' ? 'succeeded' : job.status === 'FAILED' ? 'failed' : job.status === 'RUNNING' ? 'running' : job.status === 'PENDING' ? 'queued' : 'unknown'
    for (const [phase, module] of PHASES) {
      const p = job.phases?.[phase]
      if (!p || !['RUNNING', 'SUCCEEDED', 'FAILED', 'SKIPPED'].includes(p.status)) continue
      const status: StepStatus =
        p.status === 'SUCCEEDED' ? 'succeeded' : p.status === 'FAILED' ? 'failed' : p.status === 'SKIPPED' ? 'skipped' : ['SUCCEEDED', 'FAILED'].includes(job.status) ? 'unknown' : 'active'
      const s = p.summary ?? {}
      let count: number | undefined
      if (module === 'growth' && p.status === 'SUCCEEDED') count = changes.knowledge = len(s.created_ids)
      if (module === 'world' && p.status === 'SUCCEEDED') {
        changes.selfItems = len(s.self_items_written)
        changes.signals = len(s.domain_signals_written)
        if (changes.selfItems !== undefined && changes.signals !== undefined) count = changes.selfItems + changes.signals
      }
      if (module === 'domain' && p.status === 'SUCCEEDED') {
        changes.domains = len(s.formed)
        changes.placements = len(s.placements)
        if (changes.domains !== undefined && changes.placements !== undefined) count = changes.domains + changes.placements
      }
      steps.push({ module, lane: 'background', status, count, ms: num(job.elapsed_ms?.[phase]) })
    }
    const ms = Object.values(job.elapsed_ms ?? {}).filter((v) => typeof v === 'number')
    if (background === 'succeeded' && ms.length) backgroundMs = ms.reduce((a, b) => a + b, 0)
  }

  return {
    runId,
    answer,
    answerMs: num(md(done).timing_ms),
    steps,
    attempts,
    final,
    fellBack,
    background,
    changes,
    backgroundMs,
    inputCounts: contextCounts,
  }
}

export function worldChanged(c: WorldChanges): boolean {
  return Boolean((c.knowledge ?? 0) + (c.selfItems ?? 0) + (c.signals ?? 0) + (c.domains ?? 0) + (c.placements ?? 0))
}

/** Absence is provable only when every recorded output count is explicitly zero. */
export function worldUnchanged(c: WorldChanges): boolean {
  return [c.knowledge, c.selfItems, c.signals, c.domains, c.placements].every((n) => n === 0)
}

export function traceBusy(t: RuntimeTrace): boolean {
  return t.answer === 'running' || t.background === 'queued' || t.background === 'running'
}

export type SummaryToken =
  | { key: 'personal' | 'knowledge' | 'sources' | 'addedKnowledge' | 'read'; n: number }
  | { key: 'readTitleOnly' | 'readFailed' }
  | { key: 'model'; provider: string }
  | { key: 'research'; stage: string }
  | { key: 'searched'; n: number; provider: string }
  | { key: 'fellBack' }
  | { key: 'worldUpdated' | 'noWorldUpdate' | 'digesting' | 'backgroundFailed' | 'answerFailed' }
  | { key: 'seconds'; s: string }

export function summaryTokens(t: RuntimeTrace): SummaryToken[] {
  const out: SummaryToken[] = []
  const count = (m: string) => t.steps.find((s) => s.module === m)?.count
  const personal = count('personal')
  const knowledge = count('knowledge')
  const sources = count('sources')
  const read = t.steps.find((s) => s.module === 'read')
  const research = t.steps.find((s) => s.module === 'research')
  if (research?.code) out.push({ key: 'research', stage: research.code })
  const search = t.steps.find((s) => s.module === 'search')
  if (search?.count) out.push({ key: 'searched', n: search.count, provider: search.detail ?? '' })
  if (read?.count) out.push({ key: 'read', n: read.count })
  else if (read?.code === 'METADATA_ONLY') out.push({ key: 'readTitleOnly' })
  else if (read?.status === 'failed') out.push({ key: 'readFailed' })
  if (personal) out.push({ key: 'personal', n: personal })
  if (knowledge) out.push({ key: 'knowledge', n: knowledge })
  if (sources) out.push({ key: 'sources', n: sources })
  if (t.answer === 'failed') out.push({ key: 'answerFailed' })
  if (t.final) out.push({ key: 'model', provider: t.final.provider })
  if (t.fellBack) out.push({ key: 'fellBack' })
  if (t.background === 'queued' || t.background === 'running') out.push({ key: 'digesting' })
  if (t.background === 'failed') out.push({ key: 'backgroundFailed' })
  if (t.background === 'succeeded') {
    if (t.changes.knowledge) out.push({ key: 'addedKnowledge', n: t.changes.knowledge })
    if (worldChanged(t.changes)) out.push({ key: 'worldUpdated' })
    else if (worldUnchanged(t.changes)) out.push({ key: 'noWorldUpdate' })
  }
  if (t.answerMs !== undefined) out.push({ key: 'seconds', s: (t.answerMs / 1000).toFixed(1) })
  return out
}
