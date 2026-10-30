import { useEffect, useId, useRef } from 'react'
import { ChevronDown, ChevronUp, RotateCcw, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { moduleById } from './moduleRegistry'
import { answerSummary, backgroundSummary, contextSummary, providerText, stepDetail, timelineEmptyMessage, transitionAnnouncement } from './hudPresentation'
import type { RuntimeCircuitState } from './useRuntimeCircuit'
import type { RuntimeTrace, TraceStep } from './runtimeTrace'
import './runtimeCircuit.css'

/** One recorded turn, progressively disclosed. The DOM timeline is the factual surface. */
export function RuntimeCircuit({ state }: { state: RuntimeCircuitState }) {
  const { t } = useTranslation(['home', 'board'])
  const panelId = useId()
  const titleId = useId()
  const summaryRef = useRef<HTMLButtonElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const { trace, mode, expanded, setExpanded, replay, refresh, unavailable } = state
  useEffect(() => {
    if (expanded) closeRef.current?.focus({ preventScroll: true })
  }, [expanded])

  const close = () => {
    setExpanded(false)
    requestAnimationFrame(() => summaryRef.current?.focus({ preventScroll: true }))
  }
  if (!mode) return null

  const primary = answerSummary(trace, t)
  const context = contextSummary(trace, t)
  const background = backgroundSummary(trace, t)
  const answerSteps = trace?.steps.filter((step) => step.lane !== 'background') ?? []
  const backgroundSteps = trace?.steps.filter((step) => step.lane === 'background') ?? []
  const label = (step: TraceStep) => t('board:' + (moduleById.get(step.module)?.labelKey ?? step.module))
  const row = (step: TraceStep) => (
    <li key={step.lane + '-' + step.module}>
      <details className={'sai-rc__step is-' + step.status} data-module={step.module}>
        <summary>
          <span className="sai-rc__pad" aria-hidden="true" />
          <span className="sai-rc__label">{label(step)}</span>
          <span className="sai-rc__word">{t('circuit.status.' + step.status)}</span>
          <ChevronDown className="sai-rc__step-chevron" size={14} aria-hidden="true" />
        </summary>
        <div className="sai-rc__detail">
          {trace && stepDetail(step, trace, t) && <p>{stepDetail(step, trace, t)}</p>}
          {step.sequence !== undefined && <p className="sai-rc__evidence">{t('circuit.sequence', { n: step.sequence })}</p>}
          {step.ms !== undefined && <p>{t('circuit.seconds', { s: (step.ms / 1000).toFixed(2) })}</p>}
          {step.module === 'model' && trace && <ModelAttempts trace={trace} />}
          {!step.detail && step.count === undefined && step.module !== 'model' && <p className="sai-rc__evidence">{t('circuit.recordedStep')}</p>}
        </div>
      </details>
    </li>
  )

  return (
    <section className={'sai-rc sai-rc--' + mode} aria-label={t('circuit.aria')} data-testid="contextual-hud">
      <button
        ref={summaryRef}
        type="button"
        className="sai-rc__summary"
        aria-expanded={expanded}
        aria-controls={panelId}
        onClick={() => expanded ? close() : setExpanded(true)}
        data-testid="hud-summary"
      >
        <span className="sai-rc__glyph" aria-hidden="true" />
        <span className="sai-rc__summary-copy">
          <span className="sai-rc__primary">{primary}</span>
          {context && <span className="sai-rc__context">{context}</span>}
          {background && <span className="sai-rc__background">{background}</span>}
          {unavailable && <span className="sai-rc__unavailable">{t('circuit.unavailable')}</span>}
        </span>
        {expanded ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
      </button>

      {expanded && (
        <div
          id={panelId}
          className="sai-rc__panel"
          role="region"
          aria-labelledby={titleId}
          data-testid="hud-timeline"
          onKeyDown={(event) => {
            if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close() }
          }}
        >
          <header className="sai-rc__head">
            <h2 id={titleId}>{mode === 'replay' ? t('circuit.replayTitle') : t('circuit.title')}</h2>
            <button ref={closeRef} type="button" className="sai-rc__close" onClick={close} aria-label={t('circuit.collapse')} data-testid="hud-close">
              <X size={18} aria-hidden="true" />
            </button>
          </header>
          <div className="sai-rc__panel-body">
            <p className="sai-rc__privacy">{t('circuit.factNotice')}</p>
            {unavailable && <p className="sai-rc__unavailable">{t('circuit.unavailable')}</p>}
            {answerSteps.length ? <ol className="sai-rc__lane">{answerSteps.map(row)}</ol> : <p className="sai-rc__waiting">{timelineEmptyMessage(trace, t)}</p>}
            {trace && trace.background !== 'none' && (
              <div className="sai-rc__bg">
                <h3>{t('circuit.afterAnswer')}</h3>
                <p>{background}</p>
                {backgroundSteps.length > 0 && <ol className="sai-rc__lane sai-rc__lane--bg">{backgroundSteps.map(row)}</ol>}
              </div>
            )}
            <div className="sai-rc__actions">
              <button type="button" className="sai-rc__text-btn" onClick={refresh} data-testid="hud-refresh">{t('circuit.refresh')}</button>
              {trace && ['succeeded', 'degraded', 'failed'].includes(trace.answer) && <button type="button" className="sai-rc__text-btn" onClick={replay} data-testid="hud-replay"><RotateCcw size={14} aria-hidden="true" />{t('circuit.replayAction')}</button>}
            </div>
          </div>
        </div>
      )}
      <p className="sai-rc__sr" aria-live="polite" aria-atomic="true">{transitionAnnouncement(trace, unavailable, t)}</p>
    </section>
  )
}

function ModelAttempts({ trace }: { trace: RuntimeTrace }) {
  const { t } = useTranslation(['home', 'board'])
  return (
    <ol className="sai-rc__attempts" aria-label={t('circuit.modelAttempts')} data-testid="hud-model-attempts">
      {trace.attempts.map((attempt, index) => {
        const status = attempt.ok === true ? 'succeeded' : attempt.ok === false ? 'failed'
          : trace.answer !== 'running' ? 'unknown' : attempt.started ? 'active' : 'pending'
        return (
          <li key={index} className={'is-' + status}>
            <span>{providerText(attempt.provider, t)}{attempt.model ? ' · ' + attempt.model : ''}</span>
            <span>{t('circuit.status.' + status)}</span>
            {attempt.errorCode && <code>{attempt.errorCode}</code>}
            {attempt.ms !== undefined && <span>{t('circuit.seconds', { s: (attempt.ms / 1000).toFixed(2) })}</span>}
          </li>
        )
      })}
    </ol>
  )
}
