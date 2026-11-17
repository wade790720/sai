import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { runtimeRecordFeedback, runtimeRunOutcome } from '../../../lib/runtimeApi'
import { useToast } from '../../../components/Toast'
import { feedbackOf, type Feedback as State } from '../skills/model'

/**
 * "Useful" / "Not useful" under one answer (ADR-068 N2). One choice, changeable;
 * each click appends a confirmed Outcome for the run, the latest one counts.
 */
export function Feedback({ runId }: { runId: string }) {
  const { t } = useTranslation('saiChat')
  const toast = useToast()
  const [state, setState] = useState<State>(null)
  const [busy, setBusy] = useState(false)

  // shortcut: one read per answer on screen; batch through /v1/outcomes if long threads feel slow.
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
    <span className="sn-chat-fb" role="group" aria-label={t('feedback.label')}>
      <Button variant="text" aria-pressed={state === 'useful'} disabled={busy} onClick={() => void choose(true)}>{t('feedback.useful')}</Button>
      <Button variant="text" aria-pressed={state === 'notUseful'} disabled={busy} onClick={() => void choose(false)}>{t('feedback.notUseful')}</Button>
    </span>
  )
}
