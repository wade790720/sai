import { AnimatePresence } from 'framer-motion'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import type { Citation, ReadSourceSummary } from '../../../lib/runtimeApi'
import { WhyPanel } from '../../home/WhyPanel'
import type { StreamMessage } from '../../home/types'
import { useHighlights } from '../highlight/HighlightStore'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { Feedback } from './Feedback'
import { RelatedBlock } from './RelatedBlock'
import { retrievalFallback } from '../../../lib/retrievalFallback'
import { relateOf } from './relate'

/** Workspace Knowledge citations, one per note. A link Sai read this turn
 *  (`read_now`), an attached file (`attachment`) or a highlight (`excerpt`) is not one of the user's notes. */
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

/** The person's highlights this turn used (SPEC excerpt.recall), one per highlight.
 *  `excerpts_used` lists every highlight recall put into the prompt, whether or
 *  not the model wrote an [S#] for it; excerpt citations fill in the quote.
 *  A relate layer does not change this count. */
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

/**
 * What one reply used, one line each while collapsed (plan §1 principle 2):
 * "Used n of your notes" and "Read n web pages". Full provenance stays one
 * click away in the existing WhyPanel.
 */
export function UsedLine({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('saiChat')
  const { items, inspect, openSource } = useHighlights()
  const [, setParams] = useSearchParams()
  const [open, setOpen] = useState<'highlights' | 'notes' | 'web' | 'skills' | null>(null)
  const [whyOpen, setWhyOpen] = useState(false)
  const citations = Array.isArray(message.metadata?.citations) ? message.metadata.citations : []
  const notes = knowledgeNotes(citations)
  const relate = relateOf(message.metadata?.relate)
  const highlights = highlightsFor(message)
  const reads = Array.isArray(message.metadata?.read_sources) ? (message.metadata.read_sources as ReadSourceSummary[]) : []
  const readOk = reads.filter((r) => r.status !== 'FAILED').length
  // ADR-068: the skills whose full text this turn loaded.
  const skills = Array.isArray(message.metadata?.skills_used)
    ? (message.metadata.skills_used as { skill_id?: string; name?: string }[]).filter((s) => s?.skill_id && s.name)
    : []
  // ADR-119: this turn read the person's own note (「你認識的你」).
  const aboutYou = message.metadata?.about_you_used as { headings?: string[] } | undefined
  // ADR-120: this turn carried the digest of 「Sai 認識的你」.
  const portrait = Boolean(message.metadata?.portrait_used)
  const aboutYouHeadings = Array.isArray(aboutYou?.headings) ? aboutYou.headings.filter((h) => typeof h === 'string' && h) : []
  const discovery = Array.isArray(message.metadata?.discovery)
    ? (message.metadata.discovery as { source_id?: string; title?: string; domain?: string }[])
    : []
  const fallback = retrievalFallback(message.metadata?.retrieval)
  if (!highlights.length && !notes.length && !reads.length && !skills.length && !aboutYou && !portrait && !message.run_id && !discovery.length && !relate && !fallback) return null
  const toggle = (which: 'highlights' | 'notes' | 'web' | 'skills') => setOpen((v) => (v === which ? null : which))

  return (
    <div className="sn-chat-used">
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
      {/* Amber and first: the person's own highlights are the most prominent thing (plan §1). */}
      {highlights.length > 0 && (
        <div className="sn-chat-used-row">
          <button type="button" className="sn-chat-used-toggle is-hl" aria-expanded={open === 'highlights'} onClick={() => toggle('highlights')}>
            <i aria-hidden />
            {t('used.highlights', { count: highlights.length })}
          </button>
          {open === 'highlights' && (
            <ul className="sn-chat-used-list is-hl">
              {highlights.map((c) => {
                const ex = items.find((e) => e.id === c.excerpt_id)
                const quote = c.snippet || ex?.quote || ''
                return (
                <li key={c.excerpt_id}>
                  {ex || (c.thread_id && c.message_id) ? (
                    <button
                      type="button"
                      onClick={() => {
                        // A deleted source cannot be opened; the highlight itself still can.
                        if (ex?.source_state === 'SOURCE_DELETED') inspect(ex.id)
                        // The loaded highlight knows its kind (chat, video, web); a citation only knows a chat place.
                        else openSource(ex ?? { thread_id: c.thread_id!, message_id: c.message_id!, excerpt_id: c.excerpt_id })
                      }}
                    >
                      “{quote}”
                    </button>
                  ) : (
                    `“${quote}”`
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
          <button type="button" className="sn-chat-used-toggle is-skill" aria-expanded={open === 'skills'} onClick={() => toggle('skills')}>
            <i aria-hidden />
            {t('used.skill', { count: skills.length, names: skills.map((s) => s.name).join(', ') })}
          </button>
          {open === 'skills' && (
            <ul className="sn-chat-used-list is-skill">
              {skills.map((s) => (
                <li key={s.skill_id}>
                  {/* SaiHomeNext opens the Skills page on ?skill=<id>, like ?highlight=. */}
                  <button type="button" onClick={() => setParams((p) => { p.set('skill', s.skill_id!); return p })}>{s.name}</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {message.run_id && <Feedback runId={message.run_id} />}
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
