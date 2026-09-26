import { lazy, Suspense, useSyncExternalStore, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { moduleById } from './moduleRegistry'
import { summaryTokens, type RuntimeTrace, type SummaryToken, type TraceStep } from './runtimeTrace'
import type { RuntimeCircuitState } from './useRuntimeCircuit'
import './runtimeCircuit.css'

// The 3D stage is its own chunk: fetched only when a circuit first opens on
// a wide screen, never on phones.
const Circuit3D = lazy(() => import('./RuntimeCircuit3D'))

const WIDE = '(min-width: 901px)'
const REDUCED = '(prefers-reduced-motion: reduce)'
const hasWebGL = (() => {
  try {
    const c = document.createElement('canvas')
    return Boolean(c.getContext('webgl2') || c.getContext('webgl'))
  } catch {
    return false
  }
})()
function useMedia(q: string): boolean {
  return useSyncExternalStore(
    (fn) => {
      const m = window.matchMedia(q)
      m.addEventListener('change', fn)
      return () => m.removeEventListener('change', fn)
    },
    () => window.matchMedia(q).matches,
    () => false,
  )
}

/**
 * Home's runtime circuit (WORLD-UI-003): the path THIS turn actually took,
 * growing down from Sai Core, then settling into a one-line summary.
 *
 * Observable execution facts only — module names, statuses, counts,
 * provider/model, timings. Never a prompt, an answer, a reasoning step, or
 * the text of anything it used. Plain DOM (real text, focusable summary),
 * CSS-only motion: nothing runs while the page is idle.
 */
export function RuntimeCircuit({ state }: { state: RuntimeCircuitState }) {
  const { t } = useTranslation(['home', 'board'])
  const wide = useMedia(WIDE) && hasWebGL
  const reduced = useMedia(REDUCED)
  const { trace, mode, openedAt, replay, expanded, setExpanded } = state
  if (!mode) return null

  const summary = trace ? summaryTokens(trace) : []
  const said = (tok: SummaryToken) => summaryText(tok, t)

  if (!expanded) {
    if (!trace || summary.length === 0) return null
    return (
      <button
        type="button"
        className="sai-rc__summary"
        onClick={() => setExpanded(true)}
        aria-expanded={false}
        title={t('circuit.expand')}
      >
        <span className="sai-rc__glyph" aria-hidden />
        {summary.map(said).join(' · ')}
      </button>
    )
  }

  const answer = trace?.steps.filter((s) => s.lane === 'answer') ?? []
  const context = trace?.steps.filter((s) => s.lane === 'context') ?? []
  const background = trace?.steps.filter((s) => s.lane === 'background') ?? []
  const label = (s: TraceStep) => t(`board:${moduleById.get(s.module)?.labelKey ?? s.module}`)
  const provider = (id: string) => t(`board:chip.provider_${id}`, { defaultValue: id })
  const current = currentStep(trace)

  const detail = (s: TraceStep): string | null => {
    if (!trace) return null
    if (s.module === 'capability') return s.detail ?? null
    if (s.module === 'research')
      return [
        s.code ? t(`circuit.researchStage.${s.code}`, { defaultValue: s.code }) : null,
        s.count ? t('circuit.researchSources', { n: s.count }) : null,
        s.detail ? t('circuit.researchClaims', { n: Number(s.detail) }) : null,
      ].filter(Boolean).join(' · ') || null
    if (s.module === 'model' && trace.final) return [provider(trace.final.provider), trace.final.model].filter(Boolean).join(' · ')
    if (s.module === 'model' && s.status === 'active') {
      const a = trace.attempts[trace.attempts.length - 1]
      return a ? [provider(a.provider), a.model].filter(Boolean).join(' · ') : null
    }
    if (s.module === 'response' && s.status === 'succeeded' && trace.answerMs !== undefined)
      return t('circuit.seconds', { s: (trace.answerMs / 1000).toFixed(1) })
    if (s.module === 'growth' && s.status === 'succeeded')
      return trace.changes.knowledge ? t('circuit.addedKnowledge', { n: trace.changes.knowledge }) : t('circuit.nothingNew')
    if (s.module === 'world' && s.status === 'succeeded')
      return t('circuit.worldCounts', { self: trace.changes.selfItems ?? 0, signals: trace.changes.signals ?? 0 })
    if (s.module === 'domain' && s.status === 'succeeded')
      return t('circuit.domainCounts', { formed: trace.changes.domains ?? 0, placed: trace.changes.placements ?? 0 })
    return null
  }

  const statusWord = (s: TraceStep) =>
    s.status === 'active' ? t('circuit.running') : s.status === 'failed' ? t('circuit.failed') : s.status === 'skipped' ? t('circuit.skipped') : null

  const row = (s: TraceStep, extra?: ReactNode) => (
    <li key={`${s.lane}-${s.module}`} className={`sai-rc__row is-${s.status}${s === current ? ' is-current' : ''}`}>
      <span className="sai-rc__label">{label(s)}</span>
      <span className="sai-rc__pad" aria-hidden />
      <span className="sai-rc__detail">
        {statusWord(s) && <em className="sai-rc__word">{statusWord(s)}</em>}
        {detail(s)}
        {extra}
      </span>
    </li>
  )

  // Engines that failed before the one that answered: shown only when real.
  const fallback =
    trace && trace.attempts.some((a) => a.ok === false) ? (
      <span className="sai-rc__fallback">
        {trace.attempts
          .filter((a) => a.ok === false)
          .map((a) => `${provider(a.provider)} ✕`)
          .join(' · ')}
        {trace.final ? ` → ${t('circuit.fellBack')}` : ''}
      </span>
    ) : null

  const branches =
    context.length > 0 ? (
      <span className="sai-rc__branches">
        {context.map((c) => (
          <span key={c.module} className="sai-rc__branch">
            <span className="sai-rc__branch-pad" aria-hidden />
            {label(c)} <b>{c.count}</b>
          </span>
        ))}
      </span>
    ) : null

  const bgWord =
    trace?.background === 'queued'
      ? t('circuit.queued')
      : trace?.background === 'running'
        ? t('circuit.digesting')
        : trace?.background === 'succeeded'
          ? t('circuit.bgDone')
          : trace?.background === 'failed'
            ? t('circuit.bgFailed')
            : null

  const lanes = (
    <>
      <ol className="sai-rc__lane">
        {!trace || answer.length === 0 ? (
          <li className="sai-rc__row is-active is-current">
            <span className="sai-rc__label">{t('circuit.sending')}</span>
            <span className="sai-rc__pad" aria-hidden />
            <span className="sai-rc__detail" />
          </li>
        ) : (
          answer.map((s) => row(s, s.module === 'context' ? branches : s.module === 'model' ? fallback : undefined))
        )}
      </ol>
      {trace && trace.background !== 'none' && (
        <div className={`sai-rc__bg is-${trace.background}`}>
          <p className="sai-rc__bg-caption">
            {t('circuit.afterAnswer')}
            {bgWord && <em> · {bgWord}</em>}
          </p>
          {background.length > 0 && <ol className="sai-rc__lane sai-rc__lane--bg">{background.map((s) => row(s))}</ol>}
        </div>
      )}
    </>
  )

  return (
    <section className={`sai-rc sai-rc--${mode}${wide ? ' sai-rc--3d' : ''}`} aria-label={t('circuit.aria')}>
      <header className="sai-rc__head">
        <span>
          {mode === 'replay' ? t('circuit.replayTitle') : t('circuit.title')}
          {wide && trace && trace.background !== 'none' && (
            <em className="sai-rc__head-bg">
              {' · '}
              {t('circuit.afterAnswer')}
              {bgWord && ` ${bgWord}`}
            </em>
          )}
        </span>
        {trace && (
          <span className="sai-rc__actions">
            {trace.answer !== 'running' && (
              <button type="button" className="sai-rc__close" onClick={replay}>
                ↻ {t('circuit.replayAction')}
              </button>
            )}
            <button type="button" className="sai-rc__close" onClick={() => setExpanded(false)}>
              {t('circuit.collapse')}
            </button>
          </span>
        )}
      </header>

      {wide ? (
        <>
          <Suspense fallback={lanes}>
            <Circuit3D
              trace={trace}
              replay={mode === 'replay'}
              openedAt={openedAt}
              reduced={reduced}
              onInteract={() => setExpanded(true)}
            />
          </Suspense>
        </>
      ) : (
        lanes
      )}

      {/* Major transitions only — not every event. */}
      <p className="sai-rc__sr" aria-live="polite">
        {trace?.answer === 'running' || !trace
          ? ''
          : trace.background === 'queued' || trace.background === 'running'
            ? t('circuit.srDigesting')
            : trace.background === 'succeeded'
              ? t('circuit.srDone')
              : t('circuit.srAnswered')}
      </p>
    </section>
  )
}

/** The one step to keep on screen when space is tight (narrow layouts). */
function currentStep(trace: RuntimeTrace | null): TraceStep | undefined {
  if (!trace) return undefined
  const bg = trace.steps.filter((s) => s.lane === 'background')
  const active = trace.steps.find((s) => s.status === 'active')
  return active ?? bg[bg.length - 1] ?? [...trace.steps].reverse().find((s) => s.lane === 'answer')
}

function summaryText(tok: SummaryToken, t: (k: string, o?: Record<string, unknown>) => string): string {
  switch (tok.key) {
    case 'personal':
    case 'knowledge':
    case 'sources':
    case 'addedKnowledge':
    case 'read':
      return t(`circuit.sum.${tok.key}`, { n: tok.n })
    case 'model':
      return t(`board:chip.provider_${tok.provider}`, { defaultValue: tok.provider })
    case 'research':
      return t('circuit.sum.research', { stage: t(`circuit.researchStage.${tok.stage}`, { defaultValue: tok.stage }) })
    case 'searched':
      return t('circuit.sum.searched', { n: tok.n, provider: t(`board:chip.provider_${tok.provider}`, { defaultValue: tok.provider }) })
    case 'seconds':
      return t('circuit.seconds', { s: tok.s })
    default:
      return t(`circuit.sum.${tok.key}`)
  }
}
