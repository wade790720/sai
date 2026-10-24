import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeRelate } from '../../../lib/runtimeApi'
import { CitationMark } from '../../home/CitationMark'
import { relateOf, relateView, type Relate } from './relate'

/**
 * RUNTIME-ANSWER-THEN-RELATE-001 §6: the lower layer under an answer. The
 * Librarian's picks, each with its citation and why; never merged into the answer.
 * Its title row replaces UsedLine's "Used n of your highlights".
 */
export function RelatedBlock({ raw, runId }: { raw: unknown; runId?: string | null }) {
  const { t } = useTranslation('saiChat')
  const [asked, setAsked] = useState<Relate | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const relate = asked ?? relateOf(raw)
  if (!relate) return null
  const view = relateView(relate)
  if (view === 'hidden') return null

  const ask = async () => {
    if (!runId || busy) return
    setBusy(true)
    setFailed(false)
    try {
      setAsked(relateOf(await runtimeRelate(runId)))
    } catch {
      setFailed(true)
    }
    setBusy(false)
  }

  if (view === 'ask') {
    return (
      <div className="sn-chat-used-row">
        <button type="button" className="sn-chat-used-toggle is-hl" disabled={busy || !runId} onClick={() => void ask()}>
          <i aria-hidden />
          {busy ? t('relate.asking') : t('relate.ask')}
        </button>
        {failed && <span className="sn-chat-related-note" role="status">{t('relate.error')}</span>}
      </div>
    )
  }

  return (
    <section className="sn-chat-related" aria-label={t('relate.title')}>
      <p className="sn-chat-related-head">
        <i aria-hidden />
        {view === 'list' ? t('relate.titleCount', { count: relate.related.length }) : t('relate.title')}
      </p>
      {view === 'empty' ? (
        // Decision 1: one sentence for every empty case (no catalogue, or nothing related).
        <p className="sn-chat-related-note">{t('relate.none')}</p>
      ) : (
        <ul className="sn-chat-used-list sn-chat-related-list">
          {relate.related.map((c) => (
            <li key={c.cite_id}>
              <CitationMark n={String(c.display_id || c.id)} citation={c} /> {c.title}
              {c.why && <span className="sn-chat-related-why"> · {c.why}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
