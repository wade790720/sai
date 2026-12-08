import { AnimatePresence } from 'framer-motion'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import type { Citation, ReadSourceSummary } from '../../../lib/runtimeApi'
import { WhyPanel } from '../../home/WhyPanel'
import type { StreamMessage } from '../../home/types'
import { useHighlights } from '../highlight/HighlightStore'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { Feedback } from './Feedback'
import { useCitationTitle } from '../../home/citationTitle'
import { RelatedBlock } from './RelatedBlock'
import { retrievalFallback } from '../../../lib/retrievalFallback'
import { relateOf } from './relate'

function knowledgeNotes(citations: readonly Citation[]): Citation[] {
  const seen = new Set<string>()
  return citations.filter((c) => {
    if (c.read_now || c.attachment || c.excerpt) return false
    const key = c.source_id || c.object_id || c.title
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

type Recalled = { excerpt_id: string; thread_id?: string | null; message_id?: string | null; snippet?: string | null }

/** SPEC excerpt.recall: every highlight recall put into the prompt counts,
 *  whether or not the model cited it; excerpt citations fill in the quote. */
export function highlightsFor(message: { metadata?: StreamMessage['metadata'] }): Recalled[] {
  const citations = Array.isArray(message.metadata?.citations) ? message.metadata.citations : []
  return recalledHighlights(message.metadata?.excerpts_used, citations)
}

function recalledHighlights(used: unknown, citations: readonly Citation[]): Recalled[] {
  const seen = new Set<string>()
  const rows: Recalled[] = []
  const add = (r: Recalled) => {
    if (!r.excerpt_id || seen.has(r.excerpt_id)) return
    seen.add(r.excerpt_id)
    rows.push(r)
  }
  if (Array.isArray(used)) for (const u of used as Recalled[]) add({ ...u, snippet: citations.find((c) => c.excerpt_id === u.excerpt_id)?.snippet })
  for (const c of citations) if (c.excerpt && c.excerpt_id) add({ excerpt_id: c.excerpt_id, thread_id: c.thread_id, message_id: c.message_id, snippet: c.snippet || c.title })
  return rows
}

export function UsedLine({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('saiChat')
  const { items, inspect, openSource } = useHighlights()
  const byId = useMemo(() => new Map(items.map((e) => [e.id, e])), [items])
  const [open, setOpen] = useState<'highlights' | 'notes' | 'web' | 'skills' | null>(null)
  const [whyOpen, setWhyOpen] = useState(false)
  const citations = Array.isArray(message.metadata?.citations) ? message.metadata.citations : []
  const notes = knowledgeNotes(citations)
  const titleOf = useCitationTitle()
  const relate = relateOf(message.metadata?.relate)
  const highlights = highlightsFor(message)
  const reads = Array.isArray(message.metadata?.read_sources) ? (message.metadata.read_sources as ReadSourceSummary[]) : []
  const readOk = reads.filter((r) => r.status !== 'FAILED').length
  const skills = Array.isArray(message.metadata?.skills_used)
    ? (message.metadata.skills_used as { skill_id?: string; name?: string }[]).filter((s) => s?.skill_id && s.name)
    : []
  const aboutYou = message.metadata?.about_you_used as { headings?: string[] } | undefined
  const portrait = Boolean(message.metadata?.portrait_used)
  const aboutYouHeadings = Array.isArray(aboutYou?.headings) ? aboutYou.headings.filter((h) => typeof h === 'string' && h) : []
  const discovery = Array.isArray(message.metadata?.discovery)
    ? (message.metadata.discovery as { source_id?: string; title?: string; domain?: string }[])
    : []
  const fallback = retrievalFallback(message.metadata?.retrieval)
  if (!highlights.length && !notes.length && !reads.length && !skills.length && !aboutYou && !portrait && !message.run_id && !discovery.length && !relate && !fallback) return null
  const toggle = (which: 'highlights' | 'notes' | 'web' | 'skills') => setOpen((v) => (v === which ? null : which))

  return (
    // The detail panel closes on Escape from its own row, so one key press does not close every open panel.
    <div className="sn-chat-used" onKeyDown={(e) => {
      if (e.key !== 'Escape' || !whyOpen) return
      setWhyOpen(false)
      e.currentTarget.querySelector<HTMLElement>('[data-why-toggle]')?.focus()
    }}>
      {fallback && (
        <p className="sn-chat-retrieval-fallback" role="status" data-testid="retrieval-fallback" data-reason={fallback.reason}>
          {t(`retrievalFallback.${fallback.reason}`)}
        </p>
      )}
      {relate && <RelatedBlock raw={message.metadata?.relate} />}
      {discovery.length > 0 && (
        <div className="sn-chat-used-row" data-testid="discovery">
          <span>{t('used.maybe')}</span>
          <ul>
            {discovery.map((item) => (
              <li key={item.source_id}>{item.title}{item.domain ? ` · ${item.domain}` : ''}</li>
            ))}
          </ul>
        </div>
      )}
      {highlights.length > 0 && (
        <div className="sn-chat-used-row">
          <Button variant="text" className="is-hl" aria-expanded={open === 'highlights'} onClick={() => toggle('highlights')}>
            <i className="sn-chat-used-mark is-hl" aria-hidden />
            {t('used.highlights', { count: highlights.length })}
          </Button>
          {open === 'highlights' && (
            <ul className="sn-chat-used-list is-hl">
              {highlights.map((c) => {
                const ex = byId.get(c.excerpt_id)
                const quote = c.snippet || ex?.quote || ''
                return (
                <li key={c.excerpt_id}>
                  {ex || (c.thread_id && c.message_id) ? (
                    <Link
                      onClick={() => {
                        if (ex?.source_state === 'SOURCE_DELETED') inspect(ex.id)
                        else openSource(ex ?? { thread_id: c.thread_id!, message_id: c.message_id!, excerpt_id: c.excerpt_id })
                      }}
                    >
                      "{quote}"
                    </Link>
                  ) : (
                    `"${quote}"`
                  )}
                </li>
                )
              })}
            </ul>
          )}
        </div>
      )}
      {notes.length > 0 && (
        <div className="sn-chat-used-row">
          <Button variant="text" aria-expanded={open === 'notes'} onClick={() => toggle('notes')}>
            <i className="sn-chat-used-mark" aria-hidden />
            {t('used.notes', { count: notes.length })}
          </Button>
          {open === 'notes' && (
            <ul className="sn-chat-used-list">
              {notes.map((c) => (
                <li key={c.source_id || c.object_id || c.title}>{titleOf(c) || t('used.untitledNote')}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {reads.length > 0 && (
        <div className="sn-chat-used-row">
          <Button variant="text" className="is-web" aria-expanded={open === 'web'} onClick={() => toggle('web')}>
            <i className="sn-chat-used-mark is-web" aria-hidden />
            {readOk ? t('used.web', { count: readOk }) : t('used.webFailed', { count: reads.length })}
          </Button>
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
      {aboutYou && (
        <div className="sn-chat-used-row" data-testid="about-you-used">
          <span className="sn-chat-used-note"><i aria-hidden />
            {aboutYouHeadings.length ? t('used.aboutYouHeadings', { headings: aboutYouHeadings.join('、') }) : t('used.aboutYou')}
          </span>
        </div>
      )}
      {portrait && (
        <div className="sn-chat-used-row" data-testid="portrait-used">
          <span className="sn-chat-used-note"><i aria-hidden />{t('used.portrait')}</span>
        </div>
      )}
      {skills.length > 0 && (
        <div className="sn-chat-used-row" style={{ ['--cs' as string]: PALETTES[readTheme()].skills }}>
          <Button variant="text" className="is-skill" aria-expanded={open === 'skills'} onClick={() => toggle('skills')}>
            <i className="sn-chat-used-mark is-skill" aria-hidden />
            {t('used.skill', { count: skills.length, names: skills.map((s) => s.name).join(', ') })}
          </Button>
          {open === 'skills' && (
            <ul className="sn-chat-used-list is-skill">
              {skills.map((s) => (
                <li key={s.skill_id}>
                  {s.name}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {message.run_id && <Feedback runId={message.run_id} />}
      {message.run_id && (
        <Link variant="quiet" data-why-toggle aria-expanded={whyOpen} onClick={() => setWhyOpen((v) => !v)}>
          {whyOpen ? t('used.hideDetail') : t('used.detail')}
        </Link>
      )}
      <AnimatePresence initial={false}>
        {whyOpen && message.run_id && (
          <WhyPanel key="why" runId={message.run_id} />
        )}
      </AnimatePresence>
    </div>
  )
}
