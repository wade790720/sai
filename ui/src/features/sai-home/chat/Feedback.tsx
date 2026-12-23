import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeRecordFeedback, runtimeRunOutcome } from '../../../lib/runtimeApi'
import { feedbackOf, type Feedback as State } from '../skills/model'
import { UsefulChoice } from './UsefulChoice'

/**
 * ADR-068 N2: each click appends an Outcome for the run and the latest one
 * counts, so the choice can change.
 */
export function Feedback({ runId }: { runId: string }) {
  const { t } = useTranslation('saiChat')
  const [state, setState] = useState<State>(null)

  useEffect(() => {
    let alive = true
    runtimeRunOutcome(runId).then((o) => { if (alive) setState(feedbackOf(o)) }, () => undefined)
    return () => { alive = false }
  }, [runId])

  return (
    <span className="sn-chat-fb">
      <span aria-hidden>{t('feedback.label')}</span>
      <UsefulChoice label={t('feedback.label')} useful={state && state === 'useful'}
        save={async (useful) => setState(feedbackOf(await runtimeRecordFeedback(runId, useful)))} />
    </span>
  )
}
