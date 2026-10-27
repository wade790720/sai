import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { Select } from '../../../../components/Listbox'
import {
  runtimeEssence,
  runtimeEssenceSaved,
  runtimeLibraryOriginal,
  runtimeLibrary,
  runtimeLibraryAlias,
  runtimeLibraryShelf,
  runtimeLibrarySource,
  runtimeLibrarySources,
} from '../../../../lib/runtimeApi'
import {
  importedDay,
  sameTopicOthers,
  searchQuery,
  shelfDomains,
  shelfMove,
  shelfTopics,
  toggleCollapsed,
  type LibraryPage,
  type LibrarySource,
  type LibraryTree,
} from './model'
import './library.css'

const kindLabel = (t: TFunction, kind: string | null) =>
  t(kind ? `library.kind.${kind}` : 'library.kind.FILE', { defaultValue: t('library.kind.FILE') })

/**
 * The library tab: domain, topic, then the source. One page holds the catalog.
 * "Move to" uses the shared Listbox. "Ask about this" hands the source to the
 * conversation that is already open.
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
  const [listFailed, setListFailed] = useState(false)
  const [pageId, setPageId] = useState<string | null>(null)
  const [page, setPage] = useState<LibraryPage | null>(null)
  const [pageFailed, setPageFailed] = useState(false)
  const [siblings, setSiblings] = useState<LibrarySource[]>([])
  const [moveDomain, setMoveDomain] = useState('')
  const [moveTopic, setMoveTopic] = useState('')
  const [moving, setMoving] = useState(false)
  const [moveError, setMoveError] = useState(false)
  const [essence, setEssence] = useState<{
    logic: { text: string; source_ids: string[] }[]
    stances: { source_id: string; position: string }[]
    at?: string | null
  } | null>(null)
  const [essenceError, setEssenceError] = useState(false)
  const [originalFailed, setOriginalFailed] = useState(false)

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
    return () => { gone = true }
  }, [revision])

  useEffect(() => {
    let gone = false
    setListFailed(false)
    runtimeLibrarySources({ domain: domain || undefined, topic: topic || undefined, q: q || undefined })
      .then((rows) => { if (!gone) setSources(rows) })
      .catch(() => { if (!gone) setListFailed(true) })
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
      .then((rows) => { if (!gone) setSiblings(sameTopicOthers(rows, page)) })
      .catch(() => { if (!gone) setSiblings([]) })
    return () => { gone = true }
  }, [page])

  useEffect(() => {
    if (!page) return
    setMoveDomain(page.domain ?? '')
    setMoveTopic(page.topic ?? '')
    setMoveError(false)
  }, [page])

  const chooseDomain = (name: string) => {
    setMoveDomain(name)
    const topics = tree ? shelfTopics(tree, name) : []
    setMoveTopic((prev) => (topics.includes(prev) ? prev : topics[0] ?? ''))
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
    setEssenceError(false)
    if (!target) { setEssence(null); return }
    let live = true
    runtimeEssenceSaved(target)
      .then((found) => {
        if (!live) return
        setEssence(found && found.logic?.length ? { logic: found.logic, stances: found.stances ?? [], at: found.at } : null)
      })
      .catch(() => { if (live) setEssence(null) })
    return () => { live = false }
  }, [pageId, topic])

  const runEssence = async (body: { source_ids?: string[]; topic?: string }) => {
    setEssence(null)
    setEssenceError(false)
    try {
      // The answer follows the screen language, not the language of the sources.
      const result = await runtimeEssence({ ...body, language: i18n.language })
      if (!result.ok || !Array.isArray(result.logic) || result.logic.length === 0) {
        setEssenceError(true)
        return
      }
      setEssence({ logic: result.logic, stances: result.stances, at: result.at })
    } catch {
      setEssenceError(true)
    }
  }

  const move = async () => {
    if (!page || moving) return
    const choice = shelfMove(page, { domain: moveDomain, topic: moveTopic })
    if (!choice) return
    setMoving(true)
    setMoveError(false)
    try {
      await runtimeLibraryShelf(page.id, choice)
      setDomain(choice.domain)
      setTopic(choice.topic)
      refresh()
    } catch {
      setMoveError(true)
    } finally {
      setMoving(false)
    }
  }

  const domains = tree ? shelfDomains(tree) : []
  const domainOptions = page?.domain && !domains.includes(page.domain) ? [page.domain, ...domains] : domains
  const topics = tree ? shelfTopics(tree, moveDomain) : []
  const topicOptions = page?.topic && moveDomain === page.domain && !topics.includes(page.topic)
    ? [page.topic, ...topics]
    : topics
  const choice = page ? shelfMove(page, { domain: moveDomain, topic: moveTopic }) : null

  return (
    <div className={`sn-lib${pageId ? ' has-page' : ''}`} onClick={(event) => event.stopPropagation()}>
      <nav className="sn-lib-tree" data-testid="lib-tree" data-levels="2" aria-label={t('library.tree')}>
        <h2>{t('library.tree')}</h2>
        {failed && (
          <p className="sn-lib-err">
            {t('library.failed')} <button type="button" onClick={refresh}>{t('library.retry')}</button>
          </p>
        )}
        {tree && tree.domains.length === 0 && <p className="sn-lib-note">{t('library.empty')}</p>}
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
                    onClick={() => { setDomain(item.domain); setTopic('') }}
                  >
                    <span className="sn-lib-title">{item.domain}</span>
                    <span className="sn-lib-count">{item.count}</span>
                  </button>
                </div>
                {open && (
                  <ul className="sn-lib-topics">
                    {item.topics.map((row) => (
                      <li key={row.topic}>
                        <button
                          type="button"
                          className="sn-lib-topic"
                          data-testid="lib-topic"
                          data-domain={item.domain}
                          data-topic={row.topic}
                          aria-current={domain === item.domain && topic === row.topic ? 'true' : undefined}
                          onClick={() => { setDomain(item.domain); setTopic(row.topic) }}
                        >
                          <span className="sn-lib-title">{row.topic}</span>
                          <span className="sn-lib-count">{row.count}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            )
          })}
        </ul>
      </nav>

      <section className="sn-lib-list" aria-label={t('library.sources')}>
        <h2>{t('library.sources')}</h2>
        {topic && (
          <button type="button" data-testid="lib-essence-topic" onClick={() => void runEssence({ topic })}>
            {t('library.essence')}
          </button>
        )}
        {essence && (
          <section className="sn-lib-sec sn-lib-essence" data-testid="lib-essence">
            <button type="button" className="sn-lib-essence-close" aria-label={t('library.closeEssence')} title={t('library.closeEssence')} onClick={() => setEssence(null)}>×</button>
            {essence.at && <p className="sn-lib-essence-at">{t('library.essenceAt', { date: essence.at.slice(0, 10) })}</p>}
            <span>{t('library.logic')}</span>
            <ul>
              {essence.logic.map((sentence) => (
                <li key={sentence.text}>
                  {sentence.text}
                  {sentence.source_ids.map((id) => (
                    <button type="button" key={id} className="sn-lib-cite" onClick={() => setPageId(id)}>
                      {titleOf(id)}
                    </button>
                  ))}
                </li>
              ))}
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
          </section>
        )}
        {essenceError && <p className="sn-lib-err">{t('library.essenceFailed')}</p>}
        <input
          className="sn-lib-search"
          data-testid="lib-search"
          value={query}
          placeholder={t('library.search')}
          aria-label={t('library.search')}
          onChange={(event) => setQuery(event.target.value)}
        />
        {listFailed && <p className="sn-lib-err">{t('library.failed')}</p>}
        {sources && sources.length === 0 && <p className="sn-lib-note">{q ? t('library.noMatch') : t('library.empty')}</p>}
        {sources && sources.length > 0 && (
        <div className="sn-lib-row sn-lib-cols" aria-hidden="true">
          <span>{t('library.colTitle')}</span>
          <span>{t('library.colKind')}</span>
          <span>{t('library.colImported')}</span>
          <span>{t('library.colStatus')}</span>
          <span>{t('library.colCited')}</span>
        </div>
        )}
        <ul>
          {sources?.map((source) => {
            const day = importedDay(source.imported_at)
            return (
              <li key={source.id}>
                <button
                  type="button"
                  className="sn-lib-row"
                  data-testid="lib-source"
                  data-source-id={source.id}
                  data-domain={source.domain}
                  data-topic={source.topic}
                  data-title={source.title}
                  aria-current={pageId === source.id ? 'true' : undefined}
                  onClick={() => setPageId(source.id)}
                >
                  <span className="sn-lib-title">{source.title}</span>
                  <span className="sn-lib-kind">{kindLabel(t, source.source_kind)}</span>
                  <span className="sn-lib-meta">{day ?? '—'}</span>
                  <span className="sn-lib-meta">{source.active ? t('library.active') : t('library.staged')}</span>
                  <span className="sn-lib-meta">{t('library.citations', { count: source.citation_count })}</span>
                </button>
              </li>
            )
          })}
        </ul>
      </section>

      {pageId && (
        <aside className="sn-lib-drawer" role="dialog" aria-label={page?.title ?? t('library.sources')} data-testid="lib-page">
          <div className="sn-lib-head">
            <h3>{page?.title ?? '…'}</h3>
            <button type="button" className="sn-lib-x" aria-label={t('library.close')} onClick={() => setPageId(null)}>×</button>
          </div>
          {pageFailed && <p className="sn-lib-err">{t('library.failed')}</p>}
          {page && (
            <>
              <div className="sn-lib-sec">
                <span>{t('library.summary')}</span>
                <p>{page.summary || t('library.noneYet')}</p>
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
                  : <ul>{page.candidates.map((item) => <li key={item.id}>{item.title}</li>)}</ul>}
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
              <div className="sn-lib-sec">
                <span>{t('library.move')}</span>
                <div className="sn-lib-move">
                  <Select
                    testId="lib-move-domain"
                    label={t('library.domain')}
                    value={moveDomain}
                    options={domainOptions.map((name) => ({ value: name, label: name }))}
                    onChange={chooseDomain}
                  />
                  <Select
                    testId="lib-move-topic"
                    label={t('library.topic')}
                    value={moveTopic}
                    options={topicOptions.map((name) => ({ value: name, label: name }))}
                    onChange={setMoveTopic}
                  />
                </div>
                {moveError && <p className="sn-lib-err">{t('library.moveFailed')}</p>}
              </div>
              <div className="sn-lib-actions">
                <button type="button" data-testid="lib-move" disabled={!choice || moving} onClick={() => void move()}>
                  {t('library.moveAction')}
                </button>
                <button type="button" data-testid="lib-essence-source" onClick={() => void runEssence({ source_ids: [page.id] })}>
                  {t('library.essence')}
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
