import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ActivateConsent } from '../../collection/ActivateConsent'
import {
  runtimeActivateStaged,
  runtimeEssence,
  runtimeEssenceSaved,
  runtimeLibraryAcceptAll,
  runtimeLibraryDecide,
  runtimeLibraryProposals,
  runtimeLibraryReorgPreview,
  RuntimeHttpError,
  runtimeLibraryGrant,
  runtimeLibraryJob,
  runtimeLibraryJobCancel,
  runtimeLibraryJobRetry,
  runtimeLibraryJobs,
  runtimeLibraryJobStart,
  type ReorgPreview,
  runtimeLibraryOrder,
  runtimeLibraryOriginal,
  runtimeLibrary,
  runtimeLibraryAlias,
  runtimeLibraryRename,
  runtimeLibraryShelf,
  runtimeLibrarySource,
  runtimeLibrarySources,
} from '../../../../lib/runtimeApi'
import {
  grownLabel,
  importedDay,
  jobActive,
  jobPhase,
  jobReasonKey,
  jobNeedsNewRun,
  jobRetryable,
  providerErrorKey,
  proposalChanges,
  quoteLocator,
  reasonKey,
  sameTopicOthers,
  searchQuery,
  sourceListNote,
  toggleCollapsed,
  withCode,
  withoutDecided,
  type LibraryPage,
  type EssenceConflict,
  type LibraryJob,
  type LibraryProposal,
  type SentenceEvidence,
  type LibrarySource,
  type LibraryTopic,
  type LibraryTree,
} from './model'
import { OriginalBody } from './OriginalMarkdown'
import { OrderGrip } from './OrderGrip'
import { dropTarget, moved, placeErrorKey, useDraftRows } from './shelfGesture'
import './library.css'

const STAGED_PREFIX = 'source.ingest.'

const kindLabel = (t: TFunction, kind: string | null) =>
  t(kind ? `library.kind.${kind}` : 'library.kind.FILE', { defaultValue: t('library.kind.FILE') })

/**
 * The library tab: domain, topic, then the source. One page holds the catalog.
 * "Ask about this" hands the source to the conversation that is already open.
 */

export function LibraryView({ closeToken, onDrawer, onAsk }: {
  closeToken: number
  onDrawer: (open: boolean) => void
  onAsk?: (source: { id: string; title: string; summary: string }) => void
}) {
  const { t, i18n } = useTranslation('saiShell')
  const [tree, setTree] = useState<LibraryTree | null>(null)
  const [failed, setFailed] = useState(false)
  const [revision, setRevision] = useState(0)
  const [closed, setClosed] = useState<Set<string>>(() => new Set())
  const [domain, setDomain] = useState('')
  const [topic, setTopic] = useState('')
  const [query, setQuery] = useState('')
  const [q, setQ] = useState('')
  const [sources, setSources] = useState<LibrarySource[] | null>(null)
  const [searchMeta, setSearchMeta] = useState<{ q: string; terms: string[]; fallback: string; rewritten: boolean } | null>(null)
  const [listFailed, setListFailed] = useState(false)
  const [pageId, setPageId] = useState<string | null>(null)
  const [page, setPage] = useState<LibraryPage | null>(null)
  // The display name being edited, or null. Owner 2026-10-28: the title can be changed by hand.
  const [editing, setEditing] = useState<string | null>(null)
  const [renameError, setRenameError] = useState(false)
  const [pageFailed, setPageFailed] = useState(false)
  const [siblings, setSiblings] = useState<LibrarySource[]>([])
  const [picked, setPicked] = useState<string | null>(null)
  const [placeError, setPlaceError] = useState<string | false>(false)
  const [orderError, setOrderError] = useState(false)
  const [essence, setEssence] = useState<{
    summary?: string
    logic: { text: string; source_ids: string[] }[]
    stances: { source_id: string; position: string }[]
    at?: string | null
    question?: string
    stale?: boolean
    evidence?: SentenceEvidence[]
    conflicts?: EssenceConflict[]
  } | null>(null)
  /** API error code from POST /v1/essence, or 'failed' for a network/throw. */
  const [essenceError, setEssenceError] = useState<string | null>(null)
  const [essenceBusy, setEssenceBusy] = useState(false)
  const [originalFailed, setOriginalFailed] = useState(false)
  // LIB-ACTIVATE-GROWTH-GRANT-001: the later-consent entry. A source activated without consent can be grown from here.
  const [growAsking, setGrowAsking] = useState(false)
  const [growBusy, setGrowBusy] = useState(false)
  const [growNote, setGrowNote] = useState<{ kind: 'done' | 'none' | 'failed'; reason?: string } | null>(null)
  // LIBRARY-REORG-001: Sai's suggestions. Nothing moves until the Owner accepts.
  const [reorgOpen, setReorgOpen] = useState(false)
  const [consent, setConsent] = useState(false)
  const [proposals, setProposals] = useState<LibraryProposal[]>([])
  const [reorgBusy, setReorgBusy] = useState(false)
  const [reorgNote, setReorgNote] = useState<'failed' | 'none' | 'consent' | 'changed' | 'nomodel' | null>(null)
  // ADR-081: the consent is for what this preview names, nothing more.
  const [preview, setPreview] = useState<ReorgPreview | null>(null)
  // LIBRARY-JOBS-001: the organize run is a job under a grant; the panel follows it.
  const [job, setJob] = useState<LibraryJob | null>(null)
  // Proposals that were not applied, with why: 'stale' or a no_free_*_code (codes are never reused).
  const [blocked, setBlocked] = useState<Record<string, string>>({})
  // Changes with every shelf or page switch, so a late answer for an old view is dropped.
  const viewTicket = useRef(0)
  useEffect(() => {
    viewTicket.current += 1
    setOriginalFailed(false)
    setGrowAsking(false)
    setGrowNote(null)
    setPlaceError(false)
    setEditing(null)
    setRenameError(false)
  }, [pageId])

  const refresh = useCallback(() => setRevision((n) => n + 1), [])
  useEffect(() => { onDrawer(pageId !== null) }, [pageId, onDrawer])
  useEffect(() => { if (closeToken) setPageId(null) }, [closeToken])
  useEffect(() => {
    const id = window.setTimeout(() => setQ(searchQuery(query)), 200)
    return () => window.clearTimeout(id)
  }, [query])

  useEffect(() => {
    let gone = false
    setFailed(false)
    runtimeLibrary()
      .then((next) => { if (!gone) setTree(next) })
      .catch(() => { if (!gone) setFailed(true) })
    // A pending queue survives a reload.
    runtimeLibraryProposals()
      .then((rows) => { if (!gone) setProposals(rows) })
      .catch(() => { if (!gone) setProposals([]) })
    return () => { gone = true }
  }, [revision])

  useEffect(() => {
    let gone = false
    setListFailed(false)
    runtimeLibrarySources({ domain: domain || undefined, topic: topic || undefined, q: q || undefined })
      .then((body) => {
        if (gone) return
        setSources(body.sources)
        setSearchMeta(body.search)
      })
      .catch(() => { if (!gone) { setListFailed(true); setSearchMeta(null) } })
    return () => { gone = true }
  }, [domain, topic, q, revision])

  useEffect(() => {
    if (!pageId) { setPage(null); setPageFailed(false); return }
    let gone = false
    setPageFailed(false)
    runtimeLibrarySource(pageId)
      .then((next) => { if (!gone) setPage(next) })
      .catch(() => { if (!gone) { setPage(null); setPageFailed(true) } })
    return () => { gone = true }
  }, [pageId, revision])

  useEffect(() => {
    if (!page?.domain || !page.topic) { setSiblings([]); return }
    let gone = false
    runtimeLibrarySources({ domain: page.domain, topic: page.topic })
      .then((body) => { if (!gone) setSiblings(sameTopicOthers(body.sources, page)) })
      .catch(() => { if (!gone) setSiblings([]) })
    return () => { gone = true }
  }, [page])

  // Picking a shelf in the catalog closes the open source page, so the essence shown
  // is the new shelf's, not the previous source's.
  // Owner 2026-10-28: nothing from the previous shelf stays on screen. The organize panel
  // closes too (its latest job comes back when it opens), and the consent is asked again.
  // A staged source's id is `source.ingest.<run_id>`; the run id names its staging run.
  const growRunId = (id: string) => (id.startsWith(STAGED_PREFIX) && id.length > STAGED_PREFIX.length ? id.slice(STAGED_PREFIX.length) : null)
  const grow = async (runId: string, grantId?: string) => {
    setGrowAsking(false); setGrowBusy(true); setGrowNote(null)
    try {
      const result = await runtimeActivateStaged(runId, grantId)
      const g = result.growth
      if (g?.ran) setGrowNote({ kind: 'done' })
      else setGrowNote({ kind: 'none', reason: g?.already_grown ? 'already_grown' : g?.no_change_reason ?? 'unknown' })
      refresh()
    } catch {
      setGrowNote({ kind: 'failed' })
    } finally {
      setGrowBusy(false)
    }
  }
  const rename = async () => {
    if (!page || editing === null || !editing.trim()) return
    setRenameError(false)
    try {
      await runtimeLibraryRename(page.id, editing)
      setEditing(null)
      refresh()
    } catch {
      setRenameError(true)
    }
  }
  const topicCount = tree?.domains.find((item) => item.domain === domain)?.topics.find((row) => row.topic === topic)?.count ?? 0

  const openShelf = (nextDomain: string, nextTopic: string) => {
    viewTicket.current += 1
    setDomain(nextDomain)
    setTopic(nextTopic)
    setPageId(null)
    setEssence(null)
    setEssenceError(null)
    setQuery('')
    setQ('')
    setPlaceError(false)
    setPicked(null)
    setOriginalFailed(false)
    setReorgOpen(false)
    setReorgNote(null)
    setConsent(false)
    setBlocked({})
  }

  const place = async (id: string, nextDomain: string, nextTopic: string) => {
    const source = sources?.find((item) => item.id === id)
    if (source && source.domain === nextDomain && (source.topic ?? '') === nextTopic) {
      setPicked(null)
      return
    }
    setPlaceError(false)
    try {
      await runtimeLibraryShelf(id, { domain: nextDomain, topic: nextTopic })
      setPicked(null)
      setDomain(nextDomain)
      setTopic(nextTopic)
      setPageId(null)
      refresh()
    } catch (err) {
      const code = err instanceof RuntimeHttpError ? err.code : null
      setPlaceError(placeErrorKey(code))
    }
  }

  // PDF, images and text open in a new tab; HTML and other types download, so no script in them runs here.
  const openOriginal = async (id: string, inlineHint: boolean) => {
    setOriginalFailed(false)
    // The tab opens inside the click, or a popup blocker stops it; only for types that open inline.
    const tab = inlineHint ? window.open('', '_blank') : null
    try {
      const { blob, name, inline } = await runtimeLibraryOriginal(id)
      const url = URL.createObjectURL(blob)
      if (inline && tab) {
        tab.location.href = url
      } else {
        tab?.close()
        const link = document.createElement('a')
        link.href = url
        link.download = name
        link.click()
      }
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch {
      tab?.close()
      setOriginalFailed(true)
    }
  }

  // A source is named by its title; the raw id is only a fallback.
  const titleOf = (id: string) => sources?.find((item) => item.id === id)?.title ?? (page?.id === id ? page.title : id)

  // A saved essence shows again when its source (or, with no source open, its topic) opens.
  useEffect(() => {
    const target = pageId ? { source_ids: [pageId] } : topic ? { topic } : null
    setEssenceError(null)
    if (!target) { setEssence(null); return }
    let live = true
    runtimeEssenceSaved({ ...target, language: i18n.language })
      .then((found) => {
        if (!live) return
        setEssence(found && found.logic?.length
          ? { summary: found.summary, logic: found.logic, stances: found.stances ?? [], at: found.at, question: found.question, stale: found.stale,
              evidence: found.evidence, conflicts: found.conflicts }
          : null)
      })
      .catch(() => { if (live) setEssence(null) })
    return () => { live = false }
  }, [pageId, topic, i18n.language])

  const runEssence = async (body: { source_ids?: string[]; topic?: string }) => {
    if (essenceBusy) return
    const ticket = viewTicket.current
    setEssence(null)
    setEssenceError(null)
    setEssenceBusy(true)
    try {
      // The answer follows the screen language, not the language of the sources.
      const result = await runtimeEssence({ ...body, language: i18n.language })
      if (ticket !== viewTicket.current) return // the person moved on; this answer is for another view
      if (!result.ok || !Array.isArray(result.logic) || result.logic.length === 0) {
        // Prefer the runtime's error code so the message does not blame missing sources
        // when the model failed or returned unusable logic.
        setEssenceError(result.error || 'failed')
        return
      }
      setEssence({ summary: result.summary, logic: result.logic, stances: result.stances, at: result.at, question: result.question, stale: false,
        evidence: result.evidence, conflicts: result.conflicts })
    } catch {
      if (ticket === viewTicket.current) setEssenceError('failed')
    } finally {
      if (ticket === viewTicket.current) setEssenceBusy(false)
    }
  }

  const loadPreview = useCallback(async () => {
    setConsent(false)
    try {
      const next = await runtimeLibraryReorgPreview()
      setPreview(next)
      if (!next.provider && next.count > 0) setReorgNote('nomodel')
    } catch {
      setPreview(null)
      setReorgNote('failed')
    }
  }, [])
  useEffect(() => { if (reorgOpen) void loadPreview() }, [reorgOpen, loadPreview])

  // The latest job comes back when the panel opens (for example after a reload).
  useEffect(() => {
    if (!reorgOpen) return
    let gone = false
    runtimeLibraryJobs()
      .then((jobs) => { if (!gone && jobs[0] && (jobActive(jobs[0]) || jobRetryable(jobs[0]) || jobNeedsNewRun(jobs[0]))) setJob(jobs[0]) })
      .catch(() => undefined)
    return () => { gone = true }
  }, [reorgOpen])

  // Sources changed after consent: show the current sources and ask for consent again (loadPreview clears it).
  const needsNewRun = jobNeedsNewRun(job)
  useEffect(() => { if (reorgOpen && needsNewRun) void loadPreview() }, [reorgOpen, needsNewRun, loadPreview])

  // Follow a moving job; when it finishes, show its suggestions.
  useEffect(() => {
    if (!job || !jobActive(job)) return
    const id = window.setTimeout(() => {
      runtimeLibraryJob(job.id)
        .then(async (next) => {
          setJob(next)
          if (next.state === 'SUCCEEDED') {
            const rows = await runtimeLibraryProposals()
            setProposals(rows)
            setBlocked({})
            if (rows.length === 0) setReorgNote('none')
          }
        })
        .catch(() => setReorgNote('failed'))
    }, 800)
    return () => window.clearTimeout(id)
  }, [job])

  const reorganize = async () => {
    if (!consent || !preview) { setReorgNote('consent'); return }
    setReorgBusy(true)
    setReorgNote(null)
    try {
      const grant = await runtimeLibraryGrant(preview)
      setJob(await runtimeLibraryJobStart(grant.id))
    } catch (err) {
      // 409: the sources or the provider changed after the Owner agreed. Show the new preview.
      if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') {
        setReorgNote('changed')
        await loadPreview()
      } else {
        setReorgNote('failed')
      }
    } finally {
      setReorgBusy(false)
    }
  }

  const cancelJob = async () => {
    if (!job) return
    try { setJob(await runtimeLibraryJobCancel(job.id)) } catch { setReorgNote('failed') }
  }

  // Retry needs the Owner's consent again: a new grant from the current preview, then the same job.
  const retryJob = async () => {
    if (!job || !consent || !preview) { setReorgNote('consent'); return }
    setReorgBusy(true)
    try {
      const grant = await runtimeLibraryGrant(preview)
      setJob(await runtimeLibraryJobRetry(job.id, grant.id))
    } catch (err) {
      if (err instanceof RuntimeHttpError && err.code === 'consent_mismatch') {
        setReorgNote('changed')
        await loadPreview()
      } else {
        setReorgNote('failed')
      }
    } finally {
      setReorgBusy(false)
    }
  }

  const decide = async (id: string, decision: 'accept' | 'reject') => {
    try {
      await runtimeLibraryDecide(id, decision)
      setProposals((list) => withoutDecided(list, new Set([id])))
      if (decision === 'accept') refresh()
    } catch (err) {
      // 409: the shelf changed after the suggestion, or no code is left; the server applied nothing.
      const why = err instanceof RuntimeHttpError && err.code?.startsWith('no_free_') ? err.code : 'stale'
      setBlocked((prev) => ({ ...prev, [id]: why }))
    }
  }

  const acceptAll = async () => {
    setReorgBusy(true)
    try {
      const result = await runtimeLibraryAcceptAll()
      const left: Record<string, string> = { ...(result.no_code ?? {}) }
      for (const id of result.stale) left[id] = 'stale'
      setBlocked(left)
      setProposals((list) => list.filter((item) => item.id in left))
      refresh()
    } catch {
      setReorgNote('failed')
    } finally {
      setReorgBusy(false)
    }
  }

  return (
    <div className={`sn-lib${pageId ? ' has-page' : ''}`} onClick={(event) => event.stopPropagation()}>
      <nav className="sn-lib-tree" data-testid="lib-tree" data-levels="2" aria-label={t('library.tree')}>
        <h2>{t('library.tree')}</h2>
        {failed && (
          <p className="sn-lib-err">
            {t('library.failed')} <button type="button" onClick={refresh}>{t('library.retry')}</button>
          </p>
        )}
        {tree && tree.domains.length === 0 && <p className="sn-lib-note">{t('library.empty')} {t('library.emptyHint')}</p>}
        <ul>
          {tree?.domains.map((item) => {
            const open = !closed.has(item.domain)
            return (
              <li key={item.domain}>
                <div className="sn-lib-domain">
                  <button
                    type="button"
                    aria-expanded={open}
                    aria-label={t(open ? 'library.collapse' : 'library.expand', { name: item.domain })}
                    onClick={() => setClosed((prev) => toggleCollapsed(prev, item.domain))}
                  >{open ? '▾' : '▸'}</button>
                  <button
                    type="button"
                    data-testid="lib-domain"
                    data-domain={item.domain}
                    aria-current={domain === item.domain && !topic ? 'true' : undefined}
                    onClick={() => openShelf(item.domain, '')}
                  >
                    <span className="sn-lib-title">{withCode(item.code, item.domain)}</span>
                    <span className="sn-lib-count">{item.count}</span>
                  </button>
                </div>
                {open && (
                  <ul className="sn-lib-topics">
                    <DomainTopics
                      topics={item.topics}
                      domainName={item.domain}
                      currentDomain={domain}
                      currentTopic={topic}
                      picked={picked}
                      onOpen={openShelf}
                      onPlace={(id, nextDomain, nextTopic) => void place(id, nextDomain, nextTopic)}
                    />
                    {(item.direct_sources ?? []).map((row) => (
                      <li key={row.id}>
                        <button
                          type="button"
                          className="sn-lib-topic sn-lib-direct"
                          data-testid="lib-direct-source"
                          data-domain={item.domain}
                          data-id={row.id}
                          aria-current={pageId === row.id ? 'true' : undefined}
                          onClick={() => { openShelf(item.domain, ''); setPageId(row.id) }}
                        >
                          <span className="sn-lib-title">{withCode(row.code ?? null, row.title)}</span>
                        </button>
                      </li>
                    ))}
                    <li>
                      <button type="button" className="sn-lib-direct-drop" data-testid="lib-drop-direct" data-domain={item.domain}
                        data-drop-domain={item.domain} data-drop-topic=""
                        onClick={() => { if (picked) void place(picked, item.domain, '') }}>
                        {t('library.noTopic')}
                      </button>
                    </li>
                  </ul>
                )}
              </li>
            )
          })}
        </ul>
      </nav>

      <section className="sn-lib-list" aria-label={t('library.sources')}>
        <h2>{t('library.sources')}</h2>
        <div className="sn-lib-tools">
          {topic && topicCount > 0 && (
            <button
              type="button"
              data-testid="lib-essence-topic"
              disabled={essenceBusy}
              aria-busy={essenceBusy}
              onClick={() => void runEssence({ topic })}
            >
              {essenceBusy && <span className="sn-lib-wait" aria-hidden />}
              {essenceBusy ? t('library.essenceRunning') : t('library.essenceTopic', { count: topicCount })}
            </button>
          )}
          <button type="button" data-testid="lib-reorg" aria-expanded={reorgOpen} onClick={() => setReorgOpen((open) => !open)}>
            {t('library.reorg')}
            {proposals.length > 0 && <span className="sn-lib-count">{t('library.reorgCount', { count: proposals.length })}</span>}
          </button>
        </div>
        {reorgOpen && (
          <section className="sn-lib-sec sn-lib-reorg" data-testid="lib-reorg-panel" aria-label={t('library.reorgTitle')}>
            <button type="button" className="sn-lib-essence-close" aria-label={t('library.reorgClose')} title={t('library.reorgClose')} onClick={() => setReorgOpen(false)}>×</button>
            <span>{t('library.reorgTitle')}</span>
            {preview && preview.count === 0 && <p className="sn-lib-note">{t('library.reorgNone')}</p>}
            {preview && preview.provider && preview.count > 0 && (
              <p className="sn-lib-note" data-testid="lib-reorg-disclosure" data-provider={preview.provider} data-count={preview.count}>
                {t('library.reorgDisclosure', { count: preview.count, provider: preview.chain?.length
                  ? t('library.reorgChain', { provider: preview.provider, chain: preview.chain.join(' → ') })
                  : preview.model ? `${preview.provider} · ${preview.model}` : preview.provider })}
              </p>
            )}
            <label className="sn-lib-consent">
              <input type="checkbox" data-testid="lib-reorg-consent" checked={consent} disabled={!preview?.provider || !preview.count} onChange={(event) => { setConsent(event.target.checked); setReorgNote(null) }} />
              {t('library.reorgConsent')}
            </label>
            <div className="sn-lib-actions">
              <button type="button" data-testid="lib-reorg-run" disabled={reorgBusy || jobActive(job) || !consent || !preview?.provider || !preview.count} onClick={() => void reorganize()}>
                {reorgBusy ? t('library.reorgRunning') : t('library.reorgStart')}
              </button>
              {proposals.length > 1 && (
                <button type="button" className="primary" data-testid="lib-reorg-accept-all" disabled={reorgBusy} onClick={() => void acceptAll()}>
                  {t('library.reorgAcceptAll')}
                </button>
              )}
            </div>
            {reorgNote === 'failed' && <p className="sn-lib-err">{t('library.reorgFailed')}</p>}
            {reorgNote === 'consent' && <p className="sn-lib-err">{t('library.reorgConsentNeeded')}</p>}
            {reorgNote === 'changed' && <p className="sn-lib-err" data-testid="lib-reorg-changed">{t('library.reorgChanged')}</p>}
            {reorgNote === 'nomodel' && <p className="sn-lib-err">{t('library.reorgNoModel')}</p>}
            {preview && preview.count > 0 && !job && <p className="sn-lib-note">{t('library.job.grantNote')}</p>}
            {job && (
              <div className="sn-lib-job" data-testid="lib-job" data-state={job.state} data-reason={job.reason ?? ''}>
                <p>
                  <strong>{t(`library.job.state.${job.state}`)}</strong>
                  {jobActive(job) && <> · {t(`library.job.phase.${jobPhase(job)}`)}</>}
                  {job.provider_call?.status === 'answered' && job.provider_call.model && <span data-testid="lib-job-model"> · {[job.provider_call.provider, job.provider_call.model].join(' · ')}</span>}
                </p>
                {!jobActive(job) && job.state !== 'SUCCEEDED' && (
                  <p className={job.state === 'CANCELLED' ? 'sn-lib-note' : 'sn-lib-err'} data-testid="lib-job-reason">
                    {jobReasonKey(job) === 'provider_error'
                      ? t('library.job.providerError', {
                        engine: [job.provider_call?.provider, job.provider_call?.model].filter(Boolean).join(' · '),
                        detail: t(`library.job.errorCode.${providerErrorKey(job.phases?.provider_call?.error ?? null)}`),
                        code: job.phases?.provider_call?.error || '—',
                      })
                      : t(`library.job.reason.${jobReasonKey(job)}`)}
                  </p>
                )}
                <div className="sn-lib-actions">
                  {jobActive(job) && (
                    <button type="button" data-testid="lib-job-cancel" onClick={() => void cancelJob()}>{t('library.job.cancel')}</button>
                  )}
                  {needsNewRun && (
                    <button type="button" className="primary" data-testid="lib-job-new" disabled={reorgBusy || !consent || !preview?.count}
                      onClick={() => void reorganize()}>{t('library.job.newRun')}</button>
                  )}
                  {jobRetryable(job) && (
                    <button type="button" data-testid="lib-job-retry" disabled={reorgBusy || !consent} onClick={() => void retryJob()}>{t('library.job.retry')}</button>
                  )}
                </div>
              </div>
            )}
            {job?.state === 'SUCCEEDED' && (job.result?.counts?.over_limit ?? 0) > 0 && (
              <p className="sn-lib-err" data-testid="lib-reorg-over-limit">
                {t('library.reorgOverLimit', { count: job.result?.counts?.over_limit })}
              </p>
            )}
            {reorgNote === 'none' && <p className="sn-lib-note">{t('library.reorgNone')}</p>}
            <ul className="sn-lib-proposals">
              {proposals.map((item) => {
                const changes = proposalChanges(item)
                return (
                  <li key={item.id} data-testid="lib-proposal" data-proposal-id={item.id}>
                    <p className="sn-lib-ai">{t('library.reorgSuggested')}</p>
                    {changes.shelf && <p><s>{item.from.domain} / {item.from.topic}</s>{' → '}<strong>{item.to.domain} / {item.to.topic}</strong></p>}
                    {changes.title && <p><s>{item.from.title}</s>{' → '}<strong>{item.to.title}</strong></p>}
                    {item.reason && <p className="sn-lib-note">{t('library.reorgReason', { reason: item.reason })}</p>}
                    {blocked[item.id] && (
                      <p className="sn-lib-err" data-testid="lib-proposal-blocked" data-reason={blocked[item.id]}>
                        {t(blocked[item.id] === 'stale' ? 'library.reorgStale' : `library.noCode.${blocked[item.id]}`)}
                      </p>
                    )}
                    <div className="sn-lib-actions">
                      <button type="button" data-testid="lib-proposal-skip" onClick={() => void decide(item.id, 'reject')}>{t('library.reorgSkip')}</button>
                      <button type="button" className="primary" data-testid="lib-proposal-accept" disabled={item.id in blocked} onClick={() => void decide(item.id, 'accept')}>{t('library.reorgAccept')}</button>
                    </div>
                  </li>
                )
              })}
            </ul>
          </section>
        )}
        {essence && (
          <section className="sn-lib-sec sn-lib-essence" data-testid="lib-essence">
            <button type="button" className="sn-lib-essence-close" aria-label={t('library.closeEssence')} title={t('library.closeEssence')} onClick={() => setEssence(null)}>×</button>
            {essence.at && <p className="sn-lib-essence-at">{t('library.essenceAt', { date: essence.at.slice(0, 10) })}</p>}
            {essence.question && <p className="sn-lib-essence-at">{t('library.essenceQuestion', { question: essence.question })}</p>}
            {essence.stale && <p className="sn-lib-err" data-testid="lib-essence-stale">{t('library.essenceStale')}</p>}
            {/* With a source open, its page shows the summary; here it is for a topic. */}
            {essence.summary && !pageId && (
              <>
                <span>{t('library.summary')}</span>
                <p className="sn-lib-essence-summary" data-testid="lib-essence-summary">{essence.summary}</p>
              </>
            )}
            <span>{t('library.logic')}</span>
            <ul>
              {essence.logic.map((sentence, index) => {
                const ev = essence.evidence?.[index]
                return (
                <li key={sentence.text}>
                  {ev && (
                    <span
                      className={`sn-lib-ev sn-lib-ev-${ev.label.toLowerCase()}`}
                      data-testid="lib-evidence"
                      data-label={ev.label}
                      title={t(`library.evidence.hint${ev.label}`)}
                    >{t(`library.evidence.${ev.label}`)}</span>
                  )}
                  {sentence.text}
                  {sentence.source_ids.map((id) => (
                    <button type="button" key={id} className="sn-lib-cite" onClick={() => setPageId(id)}>
                      {titleOf(id)}
                    </button>
                  ))}
                  {ev && ev.checks.length > 0 && (
                    <details className="sn-lib-ev-why">
                      <summary>{t('library.evidence.why')}</summary>
                      <p>{t(`library.evidence.hint${ev.label}`)}</p>
                      <ul>
                        {ev.checks.map((check) => (
                          <li key={check.source_id}>
                            {titleOf(check.source_id)}
                            {check.quote && <q>{check.quote}</q>}
                            {quoteLocator(check, t) && <span className="sn-lib-note" data-testid="lib-quote-locator">{quoteLocator(check, t)}</span>}
                            {/* An inference needs no quote, so a missing one is not shown as a failure. */}
                            {!check.ok && ev.label !== 'INFERRED' && <em>{t(`library.evidence.reason.${reasonKey(check.reason)}`)}</em>}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
                )
              })}
            </ul>
            <span>{t('library.stances')}</span>
            <ul>
              {essence.stances.map((stance) => (
                <li key={stance.source_id}>
                  <button type="button" className="sn-lib-cite" onClick={() => setPageId(stance.source_id)}>{titleOf(stance.source_id)}</button>
                  {' '}{stance.position}
                </li>
              ))}
            </ul>
            {essence.conflicts && essence.conflicts.length > 0 && (
              <>
                <span>{t('library.evidence.conflicts')}</span>
                <ul>
                  {essence.conflicts.map((conflict, index) => (
                    <li key={`${conflict.about}:${index}`} data-testid="lib-conflict" data-status={conflict.status}>
                      <span
                        className={`sn-lib-ev sn-lib-ev-${conflict.status.toLowerCase()}`}
                        title={t(`library.evidence.hint${conflict.status}`)}
                      >{t(`library.evidence.${conflict.status}`)}</span>
                      {conflict.about}
                      <ul className="sn-lib-ev-sides">
                        {conflict.sides.map((side) => (
                          <li key={side.source_id}>
                            <button type="button" className="sn-lib-cite" onClick={() => setPageId(side.source_id)}>{titleOf(side.source_id)}</button>
                            {' '}{side.position}
                            {side.quote && <q>{side.quote}</q>}
                            {quoteLocator(side, t) && <span className="sn-lib-note" data-testid="lib-quote-locator">{quoteLocator(side, t)}</span>}
                            {!side.ok && <em>{t(`library.evidence.reason.${reasonKey(side.reason)}`)}</em>}
                          </li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        )}
        {essenceError && (
          <p className="sn-lib-err" data-testid="lib-essence-error" data-error={essenceError} role="alert">
            {t([`library.essenceError.${essenceError}`, 'library.essenceFailed'])}
          </p>
        )}
        <input
          className="sn-lib-search"
          data-testid="lib-search"
          value={query}
          placeholder={t('library.search')}
          aria-label={t('library.search')}
          onChange={(event) => setQuery(event.target.value)}
        />
        {listFailed && <p className="sn-lib-err">{t('library.failed')}</p>}
        {q && searchMeta && (searchMeta.fallback === 'query_rewrite' || searchMeta.fallback === 'token_match') && (
          <p className="sn-lib-note" data-testid="lib-search-meta" data-fallback={searchMeta.fallback}>
            {t('library.searchExpanded')}
          </p>
        )}
        {sources && sources.length === 0 && (() => {
          const note = sourceListNote(q, tree?.domains.length === 0)
          return note && <p className="sn-lib-note" data-testid="lib-list-note">{t(note)}</p>
        })()}
        {sources && sources.length > 0 && (
        <div className="sn-lib-row sn-lib-cols" aria-hidden="true">
          <span>{t('library.colTitle')}</span>
          <span>{t('library.colKind')}</span>
          <span>{t('library.colImported')}</span>
          <span>{t('library.colStatus')}</span>
          <span>{t('library.colCited')}</span>
        </div>
        )}
        {picked && <p className="sn-lib-note" role="status">{t('library.picked')}</p>}
        {placeError && <p className="sn-lib-err" role="alert" data-testid="lib-place-error">{t(placeError)}</p>}
        {orderError && <p className="sn-lib-err" role="alert">{t('library.orderFailed')}</p>}
        <OrderedSources
          sources={sources ?? []}
          domainName={domain}
          topicName={topic}
          canOrder={Boolean(domain) && !q}
          picked={picked}
          pageId={pageId}
          onOpen={setPageId}
          onPick={setPicked}
          onPlace={(id, nextDomain, nextTopic) => void place(id, nextDomain, nextTopic)}
          onOrderError={setOrderError}
        />
      </section>

      {pageId && (
        <aside className="sn-lib-drawer" role="dialog" aria-label={page?.title ?? t('library.sources')} data-testid="lib-page">
          <div className="sn-lib-head">
            {page && editing !== null
              ? (
                <form className="sn-lib-rename" onSubmit={(event) => { event.preventDefault(); void rename() }}>
                  <input
                    data-testid="lib-rename-input"
                    aria-label={t('library.renameLabel')}
                    value={editing}
                    maxLength={80}
                    autoFocus
                    onChange={(event) => setEditing(event.target.value)}
                    onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); setEditing(null) } }}
                  />
                  <button type="submit" data-testid="lib-rename-save" disabled={!editing.trim()}>{t('library.renameSave')}</button>
                  <button type="button" onClick={() => setEditing(null)}>{t('library.renameCancel')}</button>
                </form>
              )
              : (
                <>
                  <h3>{page?.title ?? '…'}</h3>
                  {page && (
                    <button type="button" className="sn-lib-x" data-testid="lib-rename" aria-label={t('library.rename')} title={t('library.rename')} onClick={() => setEditing(page.title)}>✎</button>
                  )}
                </>
              )}
            <button type="button" className="sn-lib-x" aria-label={t('library.close')} onClick={() => setPageId(null)}>×</button>
          </div>
          {pageFailed && <p className="sn-lib-err">{t('library.failed')}</p>}
          {renameError && <p className="sn-lib-err" data-testid="lib-rename-error">{t('library.renameFailed')}</p>}
          {page && (
            <>
              {(page.code || (page.original_title && page.original_title !== page.title)) && (
                <p className="sn-lib-note sn-lib-page-code" data-testid="lib-page-code">
                  {page.code && <span className="sn-lib-code">{page.code}</span>}
                  {page.original_title && page.original_title !== page.title && t('library.originalTitle', { title: page.original_title })}
                </p>
              )}
              {page.same_bytes_as && (
                <p className="sn-lib-note" data-testid="lib-same-bytes">
                  {t('library.sameBytes')}{' '}
                  <button type="button" className="sn-lib-cite" onClick={() => setPageId(page.same_bytes_as ?? null)}>{t('library.openSameBytes')}</button>
                </p>
              )}
              {page.revisions && page.revisions.length > 1 && (
                <p className="sn-lib-note" data-testid="lib-revisions">
                  {t('library.revisions')}
                  {page.revisions.map((rev) => (
                    <span key={rev.id}>
                      {' '}
                      {rev.current
                        ? <strong data-testid="lib-revision-current">{t('library.revision', { n: rev.revision })}</strong>
                        : <button type="button" className="sn-lib-cite" onClick={() => setPageId(rev.id)}>{t('library.revision', { n: rev.revision })}</button>}
                    </span>
                  ))}
                </p>
              )}
              {page.restored_from && (
                <p className="sn-lib-note" data-testid="lib-restored">
                  {t('library.restored', { n: page.revisions?.find((rev) => rev.id === page.restored_from)?.revision ?? '?' })}{' '}
                  <button type="button" className="sn-lib-cite" onClick={() => setPageId(page.restored_from ?? null)}>{t('library.openRestored')}</button>
                </p>
              )}
              {page.same_content && page.same_content.length > 0 && (
                <p className="sn-lib-note" data-testid="lib-same-content">
                  {t('library.sameContent')}
                  {page.same_content.map((copy) => (
                    <span key={copy.id}>
                      {' '}
                      <button type="button" className="sn-lib-cite" title={copy.path} onClick={() => setPageId(copy.id)}>{copy.path || copy.title}</button>
                    </span>
                  ))}
                </p>
              )}
              {(essence?.summary || page.summary) && (
                <div className="sn-lib-sec" data-testid="lib-page-summary">
                  <span>{t('library.summary')}</span>
                  <p>{essence?.summary || page.summary}</p>
                </div>
              )}
              <div className="sn-lib-sec" data-testid="lib-page-original">
                <span>{t('library.originalFile')}</span>
                <OriginalBody id={page.id} markdown={page.original.markdown} className="sn-lib-note" />
              </div>
              <div className="sn-lib-sec">
                <span>{t('library.original')}</span>
                {page.original.uri
                  ? <p><a href={page.original.uri} target="_blank" rel="noreferrer">{t('library.openOriginal')}</a></p>
                  : page.original.file
                    ? <p><button type="button" className="sn-lib-cite" data-testid="lib-open-original" onClick={() => void openOriginal(page.id, Boolean(page.original.inline))}>{t('library.openOriginal')}</button></p>
                    : <p>{t('library.localFile')}</p>}
                {originalFailed && <p className="sn-lib-err">{t('library.originalFailed')}</p>}
                {page.figures.map((figure, index) => (
                  figure.src
                    ? <img key={`${figure.src}:${index}`} className="sn-lib-fig" src={figure.src} alt="" />
                    : figure.path ? <p key={`${figure.path}:${index}`}>{figure.path}</p> : null
                ))}
              </div>
              <div className="sn-lib-sec">
                <span>{t('library.concepts')}</span>
                {page.concepts.length === 0
                  ? <p>{t('library.noneYet')}</p>
                  : <ul>{page.concepts.map((item) => <li key={item.id}>{item.title}</li>)}</ul>}
              </div>
              <div className="sn-lib-sec">
                <span>{t('library.candidates')}</span>
                {page.candidates.length === 0
                  ? <p>{t('library.noneYet')}</p>
                  : <ul>{page.candidates.map((item) => <li key={item.id}>{grownLabel(item, t)}</li>)}</ul>}
              </div>
              <AliasBox
                key={page.id}
                aliases={page.aliases ?? []}
                onAdd={async (alias) => {
                  await runtimeLibraryAlias(page.id, alias)
                  setPage({ ...page, aliases: [...(page.aliases ?? []), alias] })
                }}
                t={t}
              />
              <div className="sn-lib-sec" data-testid="lib-cited" data-count={page.citation_count}>
                <span>{t('library.cited')}</span>
                <p>{page.citation_count > 0 ? t('library.citedCount', { count: page.citation_count }) : t('library.citedEmpty')}</p>
              </div>
              <div className="sn-lib-sec">
                <span>{t('library.sameTopic')}</span>
                {siblings.length === 0
                  ? <p>{t('library.noneYet')}</p>
                  : (
                    <ul>
                      {siblings.map((item) => (
                        <li key={item.id}>
                          <button type="button" className="sn-lib-link" onClick={() => setPageId(item.id)}>{item.title}</button>
                        </li>
                      ))}
                    </ul>
                  )}
              </div>
              {growRunId(page.id) && (
                <div className="sn-lib-sec" data-testid="lib-grow-sec">
                  <span>{t('growthConsent.growButton')}</span>
                  {growAsking
                    ? (
                      <ActivateConsent runIds={[growRunId(page.id) as string]} busy={growBusy} growOnly
                        onConfirm={(grantId) => { const run = growRunId(page.id); if (run && grantId) void grow(run, grantId); else setGrowAsking(false) }}
                        onCancel={() => setGrowAsking(false)} />
                    )
                    : (
                      <p>
                        <button type="button" data-testid="lib-grow-source" disabled={growBusy} onClick={() => { setGrowNote(null); setGrowAsking(true) }}>
                          {t('growthConsent.growButton')}
                        </button>
                      </p>
                    )}
                  {growNote?.kind === 'done' && <p className="sn-lib-note" data-testid="lib-grow-note">{t('growthConsent.grown')}</p>}
                  {growNote?.kind === 'none' && <p className="sn-lib-note" data-testid="lib-grow-note">{t('growthConsent.notGrown', { reason: growNote.reason })}</p>}
                  {growNote?.kind === 'failed' && <p className="sn-lib-err" data-testid="lib-grow-note">{t('growthConsent.growFailed')}</p>}
                </div>
              )}
              <div className="sn-lib-actions">
                <button
                  type="button"
                  data-testid="lib-essence-source"
                  disabled={essenceBusy}
                  aria-busy={essenceBusy}
                  onClick={() => void runEssence({ source_ids: [page.id] })}
                >
                  {essenceBusy && <span className="sn-lib-wait" aria-hidden />}
                  {essenceBusy ? t('library.essenceRunning') : t('library.essence')}
                </button>
                <button
                  type="button"
                  className="primary"
                  data-testid="lib-ask"
                  onClick={() => onAsk?.({ id: page.id, title: page.title, summary: page.summary })}
                >{t('library.ask')}</button>
              </div>
            </>
          )}
        </aside>
      )}
    </div>
  )
}

/** A human name for this source. It is not a citation and it is not translated. */
function AliasBox({ aliases, onAdd, t }: { aliases: string[]; onAdd: (alias: string) => Promise<void>; t: TFunction }) {
  const [draft, setDraft] = useState('')
  const [failed, setFailed] = useState(false)
  const add = async () => {
    const alias = draft.trim()
    if (!alias) return
    setFailed(false)
    try {
      await onAdd(alias)
      setDraft('')
    } catch {
      setFailed(true)
    }
  }
  return (
    <div className="sn-lib-sec" data-testid="lib-aliases">
      <span>{t('library.aliases')}</span>
      {aliases.length === 0 ? <p>{t('library.noneYet')}</p> : <ul>{aliases.map((alias) => <li key={alias}>{alias}</li>)}</ul>}
      <form className="sn-lib-alias" onSubmit={(e) => { e.preventDefault(); void add() }}>
        <input data-testid="lib-alias" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={t('library.aliases')} placeholder={t('library.aliasPlaceholder')} />
        <button type="submit" data-testid="lib-alias-add" disabled={!draft.trim()}>{t('library.addAlias')}</button>
      </form>
      {failed && <p className="sn-lib-err">{t('library.aliasFailed')}</p>}
    </div>
  )
}

function DomainTopics({ topics, domainName, currentDomain, currentTopic, picked, onOpen, onPlace }: {
  topics: LibraryTopic[]
  domainName: string
  currentDomain: string
  currentTopic: string
  picked: string | null
  onOpen: (domain: string, topic: string) => void
  onPlace: (id: string, domain: string, topic: string) => void
}) {
  const { t } = useTranslation('saiShell')
  const [failed, setFailed] = useState(false)
  const sig = topics.map((row) => `${row.topic}:${row.count}:${row.code ?? ''}`).join('\0')
  const draft = useDraftRows(topics, sig)
  const rows = draft.rows

  const move = async (from: number, to: number) => {
    const next = moved(rows, from, to)
    if (!next) return
    draft.replace(next)
    setFailed(false)
    try {
      await runtimeLibraryOrder({ kind: 'topics', domain: domainName, ids: next.map((row) => row.topic) })
    } catch {
      draft.revert()
      setFailed(true)
    }
  }

  const drag = (from: number, x: number, y: number) => {
    const hit = dropTarget(x, y, 'topics')
    if (hit?.kind === 'index' && hit.domain === domainName) void move(from, hit.index)
  }

  return (
    <>
      {rows.map((row, index) => (
        <li key={row.topic} className="sn-lib-line" data-order-index={index} data-order-kind="topics" data-order-domain={domainName} data-drop-domain={domainName} data-drop-topic={row.topic}>
          <OrderGrip index={index} count={rows.length} label={t('library.reorder')} testId="lib-topic-grip" onMove={move} onDrag={drag} />
          <button
            type="button"
            className="sn-lib-topic"
            data-testid="lib-topic"
            data-domain={domainName}
            data-topic={row.topic}
            data-drop-domain={domainName}
            data-drop-topic={row.topic}
            aria-current={currentDomain === domainName && currentTopic === row.topic ? 'true' : undefined}
            onClick={() => {
              if (picked) onPlace(picked, domainName, row.topic)
              else onOpen(domainName, row.topic)
            }}
          >
            <span className="sn-lib-title">{withCode(row.code, row.topic)}</span>
            <span className="sn-lib-count">{row.count}</span>
          </button>
        </li>
      ))}
      {failed && <li><p className="sn-lib-err" role="alert">{t('library.orderFailed')}</p></li>}
    </>
  )
}

function OrderedSources({ sources, domainName, topicName, canOrder, picked, pageId, onOpen, onPick, onPlace, onOrderError }: {
  sources: LibrarySource[]
  domainName: string
  topicName: string
  canOrder: boolean
  picked: string | null
  pageId: string | null
  onOpen: (id: string) => void
  onPick: (id: string | null) => void
  onPlace: (id: string, domain: string, topic: string) => void
  onOrderError: (failed: boolean) => void
}) {
  const { t } = useTranslation('saiShell')
  const sig = sources.map((source) => `${source.id}:${source.title}:${source.code ?? ''}:${source.topic}`).join('\0')
  const draft = useDraftRows(sources, sig)
  const rows = draft.rows

  const move = async (from: number, to: number) => {
    const next = moved(rows, from, to)
    if (!next) return
    draft.replace(next)
    onOrderError(false)
    try {
      await runtimeLibraryOrder({ kind: 'sources', domain: domainName, topic: topicName, ids: next.map((source) => source.id) })
    } catch {
      draft.revert()
      onOrderError(true)
    }
  }

  const drag = (from: number, x: number, y: number) => {
    const hit = dropTarget(x, y, 'sources')
    if (!hit) return
    if (hit.kind === 'shelf') {
      const id = rows[from]?.id
      if (id) onPlace(id, hit.domain, hit.topic)
      return
    }
    if (hit.domain === domainName) void move(from, hit.index)
  }

  return (
    <ul>
      {rows.map((source, index) => {
        const day = importedDay(source.imported_at)
        return (
          <li key={source.id} className="sn-lib-line" data-order-index={canOrder ? index : undefined} data-order-kind={canOrder ? 'sources' : undefined} data-order-domain={canOrder ? domainName : undefined}>
            {canOrder && (
              <OrderGrip index={index} count={rows.length} label={t('library.reorder')} testId="lib-source-grip" sourceId={source.id}
                pressed={picked === source.id} onMove={move} onPick={() => onPick(picked === source.id ? null : source.id)} onDrag={drag} />
            )}
            <button
              type="button"
              className="sn-lib-row"
              data-testid="lib-source"
              data-source-id={source.id}
              data-domain={source.domain}
              data-topic={source.topic}
              data-title={source.title}
              data-code={source.code ?? ''}
              aria-current={pageId === source.id ? 'true' : undefined}
              onClick={() => onOpen(source.id)}
            >
              <span className="sn-lib-title">{source.code && <span className="sn-lib-code">{source.code}</span>}{source.title}</span>
              <span className="sn-lib-kind">{kindLabel(t, source.source_kind)}</span>
              <span className="sn-lib-meta">{day ?? '—'}</span>
              <span className="sn-lib-meta">{source.active ? t('library.active') : t('library.staged')}</span>
              <span className="sn-lib-meta">{t('library.citations', { count: source.citation_count })}</span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}
