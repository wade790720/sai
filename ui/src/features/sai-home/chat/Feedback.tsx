import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { runtimeRecordFeedback, runtimeRunOutcome } from '../../../lib/runtimeApi'
import { useToast } from '../../../components/useToast'
import { feedbackOf, type Feedback as State } from '../skills/model'

/**
 * ADR-068 N2: each click appends an Outcome for the run and the latest one
 * counts, so the choice can change.
 */
export function Feedback({ runId }: { runId: string }) {
  const { t } = useTranslation('saiChat')
  const toast = useToast()
  const [state, setState] = useState<State>(null)
  const [busy, setBusy] = useState(false)
  const labelId = useId()

  useEffect(() => {
    let alive = true
    runtimeRunOutcome(runId).then((o) => { if (alive) setState(feedbackOf(o)) }, () => undefined)
    return () => { alive = false }
  }, [runId])

  const choose = async (useful: boolean) => {
    if (busy || state === (useful ? 'useful' : 'notUseful')) return
    setBusy(true)
    try {
      setState(feedbackOf(await runtimeRecordFeedback(runId, useful)))
    } catch {
      toast(t('feedback.error'), 'error')
    }
    setBusy(false)
  }

  return (
    <span className="sn-chat-fb" role="group" aria-labelledby={labelId}>
      <span id={labelId}>{t('feedback.label')}</span>
      <Button aria-pressed={state === 'useful'} disabled={busy} onClick={() => void choose(true)}>{t('feedback.useful')}</Button>
      <Button aria-pressed={state === 'notUseful'} disabled={busy} onClick={() => void choose(false)}>{t('feedback.notUseful')}</Button>
    </span>
  )
}
