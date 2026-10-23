import { AnimatePresence } from 'framer-motion'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Citation, ReadSourceSummary } from '../../../lib/runtimeApi'
import { WhyPanel } from '../../home/WhyPanel'
import type { StreamMessage } from '../../home/types'

/** Workspace Knowledge citations, one per note. A link Sai read this turn
 *  (`read_now`) or an attached file (`attachment`) is not one of the user's notes. */
function knowledgeNotes(citations: readonly Citation[]): Citation[] {
  const seen = new Set<string>()
  return citations.filter((c) => {
    if (c.read_now || c.attachment) return false
    const key = c.source_id || c.object_id || c.title
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

/**
 * What one reply used, one line each while collapsed (plan §1 principle 2):
 * "Used n of your notes" and "Read n web pages". Full provenance stays one
 * click away in the existing WhyPanel.
 */
export function UsedLine({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('saiChat')
  const [open, setOpen] = useState<'notes' | 'web' | null>(null)
  const [whyOpen, setWhyOpen] = useState(false)
  const notes = knowledgeNotes(Array.isArray(message.metadata?.citations) ? message.metadata.citations : [])
  const reads = Array.isArray(message.metadata?.read_sources) ? (message.metadata.read_sources as ReadSourceSummary[]) : []
  const readOk = reads.filter((r) => r.status !== 'FAILED').length
  if (!notes.length && !reads.length && !message.run_id) return null
  const toggle = (which: 'notes' | 'web') => setOpen((v) => (v === which ? null : which))

  return (
    <div className="sn-chat-used">
      {notes.length > 0 && (
        <div className="sn-chat-used-row">
          <button type="button" className="sn-chat-used-toggle" aria-expanded={open === 'notes'} onClick={() => toggle('notes')}>
            <i aria-hidden />
            {t('used.notes', { count: notes.length })}
          </button>
          {open === 'notes' && (
            <ul className="sn-chat-used-list">
              {notes.map((c) => (
                <li key={c.source_id || c.object_id || c.title}>{c.title || t('used.untitledNote')}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {reads.length > 0 && (
        <div className="sn-chat-used-row">
          <button type="button" className="sn-chat-used-toggle is-web" aria-expanded={open === 'web'} onClick={() => toggle('web')}>
            <i aria-hidden />
            {readOk ? t('used.web', { count: readOk }) : t('used.webFailed', { count: reads.length })}
          </button>
          {open === 'web' && (
            <ul className="sn-chat-used-list">
              {reads.map((r, i) => (
                <li key={`${r.url}-${i}`} className={r.status === 'FAILED' ? 'is-failed' : undefined}>
                  {r.host || r.url}
                  {r.status === 'FAILED' && ` · ${t('used.couldNotOpen')}`}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {/* The one way into full provenance here: ChatView hides AssistantMessage's own Why toggle. */}
      {message.run_id && (
        <button type="button" className="sn-chat-used-why" aria-expanded={whyOpen} onClick={() => setWhyOpen((v) => !v)}>
          {whyOpen ? t('used.hideDetail') : t('used.detail')}
        </button>
      )}
      <AnimatePresence initial={false}>
        {whyOpen && message.run_id && (
          <WhyPanel key="why" runId={message.run_id} onClose={() => setWhyOpen(false)} />
        )}
      </AnimatePresence>
    </div>
  )
}
