import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Tabs } from '../../../components/Tabs'
import { Textarea } from '../../../components/Textarea'
import { runtimeHandbookAnswer, type HandbookDocument } from '../../../lib/runtimeApi'
import { HandbookBody } from './HandbookBody'
import { useKeptText } from './kept'

const MAX_ANSWER = 4000

/** One stored handbook: the text, its sources, and what only the person can add. `blocked`: no other version can be made
 * now, so no line about the answers says one will. */
export function HandbookReading({ handbook, blocked, onAnswered }: { handbook: HandbookDocument; blocked: boolean; onAnswered: (next: HandbookDocument) => Promise<void> }) {
  const { t } = useTranslation('saiShell')
  const [tab, setTab] = useKeptText('tab', 'body')
  // Kept here, so another tab or a version that arrives does not lose what is being typed.
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const draft = useCallback((id: string, text: string) => setDrafts((prev) => ({ ...prev, [id]: text })), [])
  // Only what was sent is dropped: the person can type on while the answers are being saved.
  const saved = async (next: HandbookDocument, sent: Answer[]) => {
    setDrafts((prev) => Object.fromEntries(Object.entries(prev).filter(([id, text]) => !sent.some((a) => a.question_id === id && a.text === text))))
    await onAnswered(next)
  }
  const asked = questionsOf(handbook)
  const questions = <Questions handbook={handbook} blocked={blocked} asked={asked} drafts={drafts} onDraft={draft} onSaved={saved} />
  // Without its text, what is left of a handbook is what the person answered.
  if (handbook.stale_reason === 'source_personal') return questions
  return (
    <Tabs className="hb" label={t('handbook.heading')} value={tab} onChange={setTab} tabs={[
      { id: 'body', label: t('handbook.tab.body') },
      { id: 'sources', label: t('handbook.tab.sources', { count: handbook.sources.length }) },
      { id: 'questions', label: t('handbook.tab.questions', { count: asked.length }) },
    ]}>
      {tab === 'body' && <HandbookBody key={handbook.id} handbook={handbook} />}
      {tab === 'sources' && <Coverage handbook={handbook} />}
      {tab === 'questions' && questions}
    </Tabs>
  )
}

function Coverage({ handbook }: { handbook: HandbookDocument }) {
  const { t } = useTranslation('saiShell')
  const { total, verbatim } = handbook.quote_check
  return (
    <div data-testid="v85-handbook-sources">
      <p className="why">{t('handbook.quoteCheck', { total, verbatim })}</p>
      <ul className="hbrows">
        {handbook.sources.map((s) => (
          <li key={s.id} data-source-id={s.id}>
            <b>{s.title ?? t('handbook.sourceRemoved')}</b>
            <span>{t('handbook.cited', { count: s.cited })} · {t(s.shown === 'whole' ? 'handbook.chars.whole' : 'handbook.chars.part', { read: s.chars_read, total: s.chars_total })}</span>
          </li>
        ))}
      </ul>
      <h4 className="lpoints">{t('handbook.notUsed')}</h4>
      {!handbook.not_used.length && <p className="lnone">{t('handbook.allUsed')}</p>}
      <ul className="hbrows" data-testid="v85-handbook-not-used">
        {handbook.not_used.map((s) => (
          <li key={s.id} data-source-id={s.id} data-reason={s.reason}>
            <b>{s.title ?? t('handbook.sourceRemoved')}</b>
            <span>{t([`handbook.unused.${s.reason}`, 'handbook.unused.other'])}{s.detail && ` ${t('handbook.unusedDetail', { detail: s.detail })}`}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

type Answer = { question_id: string; text: string }
interface Asked { id: string; text: string | null; answer: string; sent: boolean }

/** Every question with the answer it has now: those of this version first, then earlier ones that were answered. */
function questionsOf({ questions, replies }: HandbookDocument): Asked[] {
  const said = new Map(replies.map((r) => [r.question_id, r]))
  const row = (id: string, text: string | null): Asked => ({ id, text, answer: said.get(id)?.text ?? '', sent: said.get(id)?.in_handbook ?? false })
  return [
    ...questions.map((q) => row(q.id, q.text)),
    ...replies.filter((r) => !questions.some((q) => q.id === r.question_id)).map((r) => row(r.question_id, r.question)),
  ]
}

function Questions({ handbook, blocked, asked, drafts, onDraft, onSaved }: {
  handbook: HandbookDocument; blocked: boolean; asked: Asked[]; drafts: Record<string, string>; onDraft: (id: string, text: string) => void; onSaved: (next: HandbookDocument, sent: Answer[]) => Promise<void>
}) {
  const { t } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const changed = asked.flatMap((q) => drafts[q.id] !== undefined && drafts[q.id].trim() !== q.answer ? [{ question_id: q.id, text: drafts[q.id] }] : [])
  const waiting = handbook.replies.some((r) => !r.in_handbook) || handbook.answers.some((a) => !handbook.replies.some((r) => r.question_id === a.question_id))
  const save = async () => {
    setBusy(true); setFailed(false)
    try { await onSaved(await runtimeHandbookAnswer(handbook.id, changed), changed) } catch { setFailed(true) } finally { setBusy(false) }
  }
  return (
    <div data-testid="v85-handbook-questions">
      <p className="why">{t(!asked.length ? 'handbook.ask.none' : blocked ? 'handbook.ask.leadBlocked' : 'handbook.ask.lead')}</p>
      {waiting && !blocked && <p className="why" role="status" data-testid="v85-handbook-waiting">{t('handbook.ask.waiting')}</p>}
      {asked.map((q) => {
        const label = q.text ?? t('handbook.ask.questionRemoved')
        return (
          <div key={q.id} className="hbask" data-question-id={q.id}>
            <p>{label}</p>
            {q.answer && <p className="hbsaid"><Badge tone="accent">{t('handbook.mark.quotes_person')}</Badge> {t(q.sent ? 'handbook.ask.sent' : 'handbook.ask.notSent')}</p>}
            <Textarea rows={3} maxLength={MAX_ANSWER} aria-label={t('handbook.ask.answerTo', { question: label })} value={drafts[q.id] ?? q.answer} onChange={(e) => onDraft(q.id, e.target.value)} />
          </div>
        )
      })}
      {failed && <p className="lerr" role="alert">{t('handbook.ask.failed')}</p>}
      {asked.length > 0 && <div className="opts"><Button data-testid="v85-handbook-save" disabled={busy || !changed.length} onClick={() => void save()}>{t('handbook.ask.save')}</Button></div>}
    </div>
  )
}
