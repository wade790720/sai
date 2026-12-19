import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pencil } from 'lucide-react'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Dialog } from '../../../components/Dialog'
import { IconButton } from '../../../components/IconButton'
import { Input } from '../../../components/Input'
import { Link } from '../../../components/Link'
import { Tooltip } from '../../../components/Tooltip'
import {
  RuntimeHttpError, runtimeActivateStaged, runtimeStanding, runtimeAutoGrowthRetry, runtimeEssenceSaved, runtimeLibraryAlias, runtimeLibraryDelete,
  runtimeLibraryOriginal, runtimeLibraryRefine, runtimeLibraryRefineGet, runtimeLibraryRename, runtimeLibrarySource,
  type LibraryDeleteImpact, type RefinePreview, type RefinedDocument, type StandingState,
} from '../../../lib/runtimeApi'
import { autoGrowthReason } from '../../sai-home/knowledge/library/autoGrowth'
import { grownLabel, type LibraryCitedBy, type LibraryPage } from '../../sai-home/knowledge/library/model'
import { OriginalBody } from './OriginalMarkdown'
import { inPlace, kindLabel, monthDay, placeName, placeOf, regionsOf, routeId, routeKey, stagedRunId } from './model'
import type { LibraryContext } from './LibraryScreens'
import { RemoveRefined } from './RefinedScreen'
import { StandingPaused } from './Standing'
import { Concepts, GrownLinks, KeepAsIs, MoveToRegion, type RefinedFlag, SourceRow } from './rows'
import { engineName, modelName, providerName } from '../../../lib/engineName'

function OcrText({ ocr }: { ocr: NonNullable<LibraryPage['ocr']> }) {
  const { t } = useTranslation('saiShell')
  return (
    <div data-testid="v85-source-ocr">
      <p className="why">{t('library.ocr.by', { route: engineName(ocr.provider, ocr.model) })}</p>
      {ocr.pages?.length
        ? ocr.pages.map((p) => (
          <div key={p.page} data-testid="v85-source-ocr-page">
            <h4>{t('library.ocr.page', { n: p.page })}</h4>
            <p className={p.text ? 'locr' : 'lnone'}>{p.text || t('library.ocr.pageEmpty')}</p>
          </div>
        ))
        : <p className="locr">{ocr.text}</p>}
      {ocr.uncertain && <p className="why">{t('library.ocr.uncertain', { text: ocr.uncertain })}</p>}
      {ocr.description && <p className="why">{t('library.ocr.description', { text: ocr.description })}</p>}
    </div>
  )
}

function CitedBy({ rows, total, onOpen }: { rows: readonly LibraryCitedBy[]; total: number; onOpen: LibraryContext['onOpenAnswer'] }) {
  const { t, i18n } = useTranslation('saiShell')
  const when = (iso: string) => {
    const d = new Date(iso)
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })
  }
  return (
    <>
      <ol className="lcited" data-testid="v85-cited-by">
        {rows.map((r) => (
          <li key={r.message_id}>
            {r.deleted
              ? <span className="gone">{t('library.src.citedDeleted')}</span>
              : <Link onClick={() => onOpen(r.thread_id, r.message_id)}>{r.title || t('library.src.citedUntitled')}</Link>}
            <time dateTime={r.created_at}>{when(r.created_at)}</time>
          </li>
        ))}
      </ol>
      {total > rows.length && <p className="why">{t('library.src.citedShown', { shown: rows.length, count: total })}</p>}
    </>
  )
}

export function SourceScreen({ sourceKey: key, ctx }: { sourceKey: string | null; ctx: LibraryContext }) {
  const { t, i18n } = useTranslation('saiShell')
  const { lib } = ctx
  const id = key ? routeId(key) : null
  const [revision, setRevision] = useState(0)
  const [page, setPage] = useState<LibraryPage | null>(null)
  const loadKey = `${id}|${revision}|${i18n.language}`
  const [failedKey, setFailedKey] = useState<string | null>(null)
  const failed = failedKey === loadKey
  const summaryKey = `${id}|${i18n.language}`
  const [saved, setSaved] = useState<{ key: string; summary: string | null } | null>(null)
  const summary = saved?.key === summaryKey ? saved.summary : null
  const [originalFailed, setOriginalFailed] = useState(false)
  const [deleted, setDeleted] = useState<LibraryDeleteImpact | null>(null)
  const { notePage, refresh } = lib

  useEffect(() => {
    if (!id) return
    let live = true
    runtimeLibrarySource(id).then((next) => {
      if (!live) return
      setPage(next)
      setFailedKey(null)
      notePage(next)
    }, () => { if (live) { setPage(null); setFailedKey(loadKey) } })
    runtimeEssenceSaved({ source_ids: [id], language: i18n.language })
      .then((found) => { if (live) setSaved({ key: summaryKey, summary: found?.summary || null }) }, () => undefined)
    return () => { live = false; setFailedKey(null) }
  }, [id, loadKey, summaryKey, i18n.language, notePage])

  const reload = useCallback(() => { setRevision((n) => n + 1); refresh() }, [refresh])
  const refine = useRefine(id, revision, reload, refresh, Boolean(page?.active))
  const waiting = page?.auto_growth ? [page.auto_growth.growth, page.auto_growth.refine].some((s) => s.state === 'pending') : false
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(() => setRevision((n) => n + 1), 10_000)
    return () => window.clearInterval(timer)
  }, [waiting])

  if (!id) return <p className="lnone" role="alert">{t('library.src.notFound')}</p>
  if (deleted) {
    return (
      <div data-testid="v85-source-deleted">
        <div className="over">{t('library.paneLibrary')}</div>
        <p className="why" role="status">{deleted.already_deleted ? t('library.src.deleteAlready') : t('library.src.deleteDone', { title: deleted.title ?? '' })}</p>
        <div className="opts"><Button data-go="doc:lib">{t('library.src.backToLibrary')}</Button></div>
      </div>
    )
  }
  if (failed) return <><div className="over">{t('library.paneLibrary')}</div><p className="lnone" role="alert">{t('library.failed')} <Link onClick={() => setRevision((n) => n + 1)}>{t('library.retry')}</Link></p></>
  if (!page) return <p className="lnone" role="status">{t('library.src.loading')}</p>

  const place = placeOf(lib.tree, page)
  const revisions = [...(page.revisions ?? [])].reverse()
  const current = page.revisions?.find((r) => r.current)?.revision ?? 1
  const where = page.original.location === 'WEB' ? t('library.src.whereWeb') : page.original.location === 'CONVERSATION' ? t('library.src.whereChat') : t('library.localFile')
  const day = monthDay(page.imported_at)
  const siblings = lib.sources ? inPlace(lib.sources, page.primary_region).filter((s) => s.id !== page.id) : []

  const openOriginal = async () => {
    setOriginalFailed(false)
    if (page.original.uri) { window.open(page.original.uri, '_blank', 'noopener'); return }
    // PDF, images and text open in a new tab; HTML and other types download, so no script in them runs here.
    const tab = page.original.inline ? window.open('', '_blank') : null
    try {
      const { blob, name, inline } = await runtimeLibraryOriginal(page.id)
      const url = URL.createObjectURL(blob)
      if (inline && tab) tab.location.href = url
      else {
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

  return (
    <div data-testid="v85-lib-source-page" data-source-id={page.id}>
      <div className="over">{t('library.paneLibrary')}</div>
      <RenameTitle page={page} onRenamed={reload} />
      {page.original_title && page.original_title !== page.title && <div className="meta">{t('library.originalTitle', { title: page.original_title })}</div>}
      <div className="meta">
        {kindLabel(t, page.source_kind)} · {where}{day && ` · ${t('library.src.importedOn', { day })}`} · {t('library.versionN', { n: current })} · {t('library.src.citedTimes', { count: page.citation_count })} · {page.active ? t('library.active') : t('library.staged')}
      </div>
      <dl className="lplace" data-testid="v85-source-place">
        <dt>{t('library.src.primaryRegion')}</dt>
        <dd data-testid="v85-source-region" data-region-id={page.primary_region?.id ?? ''}>
          {place ? <Link data-go={`shelf:${place.key}`}>{placeName(t, place)}</Link> : placeName(t, { region: page.primary_region })}
          {lib.tree && <MoveToRegion source={page} regions={regionsOf(lib.tree)} onMoved={reload} />}
        </dd>
        {page.also_in.length > 0 && <>
          <dt>{t('library.src.alsoIn')}</dt>
          <dd data-testid="v85-source-also-in">{page.also_in.map((r, i) => <span key={r.id}>{i > 0 && t('library.listSep')}<Link data-go={`shelf:${routeKey(r.id)}`}>{r.name}</Link></span>)}</dd>
        </>}
        <dt>{t('library.src.sourceFolder')}</dt>
        <dd data-testid="v85-source-folder">{page.source_folder || t('library.noFolder')}</dd>
      </dl>
      <div className="libacts" data-n="lacts">
        <Button variant="primary" data-testid="v85-open-original" disabled={!page.original.uri && !page.original.file}
          title={!page.original.uri && !page.original.file ? t('library.src.originalLocal') : undefined} onClick={() => void openOriginal()}>{t('library.openOriginal')}</Button>
        <Button data-testid="v85-ask" onClick={() => ctx.onAsk({ id: page.id, title: page.title, summary: page.summary })}>{t('library.ask')}</Button>
        <Button data-testid="v85-refine-open" disabled={refine.busy}
          onClick={refine.open}>{t('library.src.refine')}</Button>
        {refine.result && !refine.result.stale && (
          <Button data-testid="v85-open-refined" data-go={`refined:${refine.result.id}`}>{t('library.src.openRefined')}</Button>
        )}
        <KeepAsIs sourceId={page.id} refined={refine.flag} onDone={reload} />
        <DeleteSource page={page} onDeleted={(impact) => { setDeleted(impact); refresh() }} />
      </div>
      {originalFailed && <p className="lerr" role="alert">{t('library.originalFailed')}</p>}
      <RefinePanel refine={refine} page={page} onKept={reload} />
      {!page.active && <ActivateSection page={page} onActivated={reload} />}
      {summary && (
        <section className="sec" data-n="lsum">
          <h3>{t('library.summary')}</h3>
          <p className="ess">{summary}</p>
        </section>
      )}
      <section className="sec" data-n="lorig">
        <h3>{t('library.originalFile')}</h3>
        {!!page.unread_chars && <p className="why" data-testid="v85-source-unread">{t('library.unread', { n: page.unread_chars })}</p>}
        {page.ocr ? <OcrText ocr={page.ocr} /> : <OriginalBody id={page.id} markdown={page.original.markdown} />}
        {page.original.uri && <p className="lpath">{page.original.uri}</p>}
        {page.figures.map((figure, i) => figure.src
          ? <img key={`${figure.src}:${i}`} className="lfig" src={figure.src} alt="" />
          : figure.path ? <p key={`${figure.path}:${i}`} className="lpath">{figure.path}</p> : null)}
      </section>
      <section className="sec" data-n="lgrow">
        <h3>{t('library.src.grown')}</h3>
        {page.concepts.length || page.candidates.length
          ? <div className="lchips">
            <Concepts concepts={page.concepts} />
            <GrownLinks items={page.candidates} label={(c) => grownLabel(c, t)} />
          </div>
          : <p className="lnone">{t('library.src.noConcepts')}</p>}
        {page.active && <AutoGrowthState page={page} onRetried={reload} />}
      </section>
      <section className="sec" data-n="lrev">
        <h3>{t('library.src.versions')}</h3>
        {revisions.length > 1
          ? <ol className="lrev">{revisions.map((r) => (
            <li key={r.id} className={r.current ? 'cur' : ''}>
              {r.current ? <b>{t('library.versionN', { n: r.revision })}</b> : <Link data-go={`src:${routeKey(r.id)}`}>{t('library.versionN', { n: r.revision })}</Link>}
              <span>{monthDay(r.imported_at)}{r.current ? ` · ${t('library.current')}` : ''}</span>
            </li>
          ))}</ol>
          : <ol className="lrev"><li className="cur"><b>{t('library.versionN', { n: 1 })}</b><span>{day}{day && ' · '}{t('library.current')}</span></li></ol>}
        {revisions.length > 1 && <p className="why">{t('library.src.oldKept')}</p>}
        {page.restored_from && <p className="why">{t('library.restored', { n: page.revisions?.find((r) => r.id === page.restored_from)?.revision ?? '?' })}</p>}
        {page.same_bytes_as && <p className="why">{t('library.sameBytes')} <Link data-go={`src:${routeKey(page.same_bytes_as)}`}>{t('library.openSameBytes')}</Link></p>}
        {(page.same_content ?? []).length > 0 && (
          <p className="why">{t('library.sameContent')} {page.same_content?.map((c) => <Link key={c.id} title={c.path} data-go={`src:${routeKey(c.id)}`}>{c.path || c.title} </Link>)}</p>
        )}
      </section>
      <section className="sec" data-n="lcite">
        <h3>{t('library.src.citedBy', { count: page.citation_count })}</h3>
        {page.citation_count > 0
          ? <CitedBy rows={page.cited_by ?? []} total={page.citation_count} onOpen={ctx.onOpenAnswer} />
          : <p className="lnone">{t('library.citedEmpty')}</p>}
      </section>
      <AliasEditor page={page} onAdded={(value) => setPage({ ...page, aliases: [...(page.aliases ?? []), value] })} />
      <section className="sec">
        <h3>{t('library.src.siblings')}</h3>
        {siblings.length ? <div className="lrows">{siblings.slice(0, 4).map((s) => <SourceRow key={s.id} s={s} />)}</div> : <p className="lnone">{t('library.src.noSiblings')}</p>}
      </section>
    </div>
  )
}

function RenameTitle({ page, onRenamed }: { page: LibraryPage; onRenamed: () => void }) {
  const { t } = useTranslation('saiShell')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameError, setRenameError] = useState(false)
  const rename = async () => {
    if (renaming === null || !renaming.trim()) return
    if (renaming.trim() === page.title) { setRenaming(null); return }
    setRenameError(false)
    try { await runtimeLibraryRename(page.id, renaming); setRenaming(null); onRenamed() } catch { setRenameError(true) }
  }
  return <>
    {renaming !== null
      ? (
        <form onSubmit={(e) => { e.preventDefault(); void rename() }}>
          <h1 className="ttl"><Input className="lrn" data-testid="v85-rename-input" aria-label={t('library.renameLabel')} value={renaming} maxLength={80} autoFocus
            onChange={(e) => setRenaming(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setRenaming(null) } }} /></h1>
          <div className="opts opts--under-title">
            <Button variant="primary" type="submit" data-testid="v85-rename-save" disabled={!renaming.trim()}>{t('library.renameSave')}</Button>
            <Button variant="text" onClick={() => setRenaming(null)}>{t('library.cancel')}</Button>
          </div>
        </form>
      )
      : (
        <h1 className="ttl">
          {page.title}
          <Tooltip label={t('library.rename')}>
            <IconButton data-testid="v85-rename" label={t('library.rename')} onClick={() => setRenaming(page.title)}><Pencil size={16} aria-hidden="true" /></IconButton>
          </Tooltip>
        </h1>
      )}
    {renameError && <p className="lerr" role="alert">{t('library.renameFailed')}</p>}
  </>
}

function AliasEditor({ page, onAdded }: { page: LibraryPage; onAdded: (alias: string) => void }) {
  const { t } = useTranslation('saiShell')
  const [aliasing, setAliasing] = useState(false)
  const [alias, setAlias] = useState('')
  const [aliasError, setAliasError] = useState(false)
  const addAlias = async () => {
    const value = alias.trim()
    if (!value) return
    setAliasError(false)
    try {
      await runtimeLibraryAlias(page.id, value)
      onAdded(value)
      setAlias(''); setAliasing(false)
    } catch { setAliasError(true) }
  }
  return (
    <section className="sec" data-n="lalias">
      <h3>{t('library.aliases')}</h3>
      <div className="lchips">
        {(page.aliases ?? []).map((a) => <Badge key={a}>{a}</Badge>)}
        {aliasing
          ? <form onSubmit={(e) => { e.preventDefault(); void addAlias() }}>
            <Input data-testid="v85-alias-input" aria-label={t('library.aliases')} placeholder={t('library.src.aliasPlaceholder')} value={alias} autoFocus
              onChange={(e) => setAlias(e.target.value)} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); setAliasing(false) } }} />
          </form>
          : <Button variant="text" data-testid="v85-alias-add" onClick={() => setAliasing(true)}>{t('library.src.addAlias')}</Button>}
      </div>
      {aliasError && <p className="lerr" role="alert">{t('library.aliasFailed')}</p>}
      <p className="why">{t('library.src.aliasHint')}</p>
    </section>
  )
}

function DeleteSource({ page, onDeleted }: { page: LibraryPage; onDeleted: (impact: LibraryDeleteImpact) => void }) {
  const { t } = useTranslation('saiShell')
  const [deleteImpact, setDeleteImpact] = useState<LibraryDeleteImpact | null>(null)
  const [deleteBusy, setDeleteBusy] = useState(false)
  const [deleteFailed, setDeleteFailed] = useState(false)
  const deleteCancel = useRef<HTMLButtonElement>(null)
  const deleteOpen = useRef<HTMLButtonElement>(null)
  const deleteWasOpen = useRef(false)
  useEffect(() => {
    if (deleteImpact) { deleteWasOpen.current = true; deleteCancel.current?.focus() }
    else if (deleteWasOpen.current) { deleteWasOpen.current = false; deleteOpen.current?.focus() }
  }, [deleteImpact])
  const askDelete = async () => {
    setDeleteFailed(false); setDeleteBusy(true)
    try {
      const impact = await runtimeLibraryDelete(page.id)
      if (impact.already_deleted) onDeleted(impact); else setDeleteImpact(impact)
    } catch { setDeleteFailed(true) } finally { setDeleteBusy(false) }
  }
  const confirmDelete = async () => {
    setDeleteFailed(false); setDeleteBusy(true)
    try {
      const result = await runtimeLibraryDelete(page.id, true)
      setDeleteImpact(null); onDeleted({ ...result, title: page.title })
    } catch { setDeleteFailed(true) } finally { setDeleteBusy(false) }
  }
  return <>
    <Button variant="text" ref={deleteOpen} data-testid="v85-delete-open" disabled={deleteBusy || deleteImpact !== null}
      onClick={() => void askDelete()}>{t('library.src.delete')}</Button>
    <Dialog open={deleteImpact !== null} onClose={() => setDeleteImpact(null)} closeLabel={t('library.cancel')}
      title={t('library.src.deleteTitle', { title: deleteImpact?.title ?? page.title })}
      footer={<>
        <Button variant="text" ref={deleteCancel} data-testid="v85-delete-cancel" onClick={() => setDeleteImpact(null)}>{t('library.cancel')}</Button>
        <Button variant="danger" data-testid="v85-delete-send" disabled={deleteBusy} onClick={() => void confirmDelete()}>{t('library.src.deleteConfirm')}</Button>
      </>}>
      {deleteImpact && <div data-testid="v85-delete-confirm">
        <ul>
          <li>{(deleteImpact.ids?.length ?? 1) > 1 ? t('library.src.deleteWholeMany', { count: deleteImpact.ids?.length }) : t('library.src.deleteWhole')}</li>
          <li data-testid="v85-delete-refined">{t('library.src.deleteRefined', { count: deleteImpact.refined ?? 0 })}</li>
          <li data-testid="v85-delete-claims">{t('library.src.deleteClaims', { count: deleteImpact.claims ?? 0 })}</li>
          <li data-testid="v85-delete-concepts">{t('library.src.deleteConcepts', { count: deleteImpact.concepts ?? 0 })}</li>
        </ul>
        <p>{t('library.src.deleteKeep')}</p>
      </div>}
    </Dialog>
    {deleteFailed && <span className="lerr" role="alert">{t('library.src.deleteFailed')}</span>}
  </>
}

/** On an active source the standing grant, read when 提煉 is pressed, starts the run at once or shows why it is paused. */
function useRefine(id: string | null, revision: number, reload: () => void, refresh: () => void, active: boolean) {
  const [open, setOpen] = useState(false)
  const [preview, setPreview] = useState<RefinePreview | null>(null)
  const [result, setResult] = useState<RefinedDocument | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [agree, setAgree] = useState(false)
  const [override, setOverride] = useState(false)
  const [stopped, setStopped] = useState<string | null>(null)
  const [standing, setStanding] = useState<StandingState | null>(null)

  useEffect(() => {
    if (!id) return
    let live = true
    runtimeLibraryRefineGet(id).then((body) => {
      if (!live) return
      setPreview(body.preview)
      setResult(body.result)
    }, () => undefined)
    return () => { live = false }
  }, [id, revision])

  const flag: RefinedFlag = result ? { id: result.id, stale: Boolean(result.stale), as_is: result.mode === 'as_is' } : null
  const send = (withOverride = override, covered = Boolean(standing)) => {
    if (!id || !preview) return
    setBusy(true); setError(null); setStopped(null)
    void runtimeLibraryRefine(id, preview, withOverride, covered).then((doc) => {
      setBusy(false)
      if (doc.mode === 'skipped') {
        setPreview({ ...preview, mode: 'skipped', calls: 0, override_calls: preview.calls, rule: doc.rule, outline: doc.outline })
        setOverride(false)
        return
      }
      if (doc.ok === false) { setError(doc.error ?? 'failed'); return }
      setResult(doc); setOpen(false); refresh()
    }, (err) => {
      const code = err instanceof RuntimeHttpError ? String(err.code || 'failed') : 'failed'
      setBusy(false)
      // The grant went off, or does not cover this source: this run asks for its own consent.
      if (code === 'standing_off' || code === 'standing_uncovered') { setStanding(null); return }
      setError(code)
      if (err instanceof RuntimeHttpError && code === 'standing_stopped') {
        setStopped(err.reason ?? 'other')
        window.dispatchEvent(new Event('sai:library'))
        // This run may be the one that paused the grant: then the paused line replaces the error.
        void runtimeStanding().then((now) => { if (now.on && now.paused) setStanding(now) }, () => undefined)
      }
    })
  }
  const openPanel = async () => {
    setAgree(false); setError(null); setOverride(false)
    if (id && preview?.mode === 'skipped' && !(flag && !flag.stale)) {
      setOpen(true)
      void runtimeLibraryRefine(id, preview).then(() => {
        window.dispatchEvent(new Event('sai:library'))
        reload()
      }, () => undefined)
      return
    }
    const now = active ? await runtimeStanding().catch(() => null) : null
    const covered = now?.on ? now : null
    setStanding(covered)
    setOpen(true)
    if (covered && !covered.paused && preview?.mode !== 'skipped') send(false, true)
  }
  return {
    isOpen: open, close: () => setOpen(false), open: () => { void openPanel() }, preview, result, flag, busy, error, stopped, agree, setAgree, override, standing,
    startOverride: () => {
      setOverride(true); setAgree(false); setError(null)
      if (standing && !standing.paused) send(true)
    },
    send: () => send(),
    removed: (now: RefinedDocument | null) => { setResult(now); refresh() },
  }
}

function RefinePanel({ refine, page, onKept }: { refine: ReturnType<typeof useRefine>; page: LibraryPage; onKept: () => void }) {
  const { t, i18n } = useTranslation('saiShell')
  const { preview, result, flag, override } = refine
  return <>
    {refine.isOpen && preview && preview.mode === 'skipped' && !override && (
      <section className="lconsent" data-testid="v85-refine-skip">
        <h4>{t('library.src.refineSkipTitle')}</h4>
        <p>{t('library.src.refineSkipWhy', {
          headings: preview.rule?.headings ?? 0,
          tables: preview.rule?.tables ?? 0,
          chars: preview.rule?.chars ?? 0,
        })}</p>
        <h4>{t('library.src.outline')}</h4>
        <ol className="lrev" data-testid="v85-refine-outline">
          {(preview.outline ?? []).map((o) => <li key={o.segment_id} data-segment-id={o.segment_id}><span>{o.text}</span></li>)}
        </ol>
        {!refine.standing && <p>{t('library.src.refineOverrideNote')}</p>}
        {!(flag && !flag.stale) && <p>{t('library.src.keepAsIsNote')}</p>}
        <div className="opts">
          <Button data-testid="v85-refine-override"
            disabled={!preview.provider || !preview.windows}
            onClick={refine.startOverride}>{t('library.src.refineOverride')}</Button>
          <KeepAsIs sourceId={page.id} refined={flag} onDone={() => { refine.close(); onKept() }} />
          <Button variant="text" onClick={refine.close}>{t('library.cancel')}</Button>
        </div>
      </section>
    )}
    {refine.isOpen && refine.standing?.paused && (preview?.mode !== 'skipped' || override) && <StandingPaused problem={refine.standing.problem} />}
    {refine.isOpen && refine.standing && !refine.standing.paused && (refine.busy || refine.error) && (
      <div data-testid="v85-refine-standing">
        {refine.busy && <p className="why" role="status">{t('library.src.refineRunning')}</p>}
        {refine.error && <p className="lerr" role="alert">{refine.error === 'standing_stopped'
          ? autoGrowthReason(t, i18n.language, { reason: refine.stopped ?? 'other', until: null })
          : t(`library.src.refineError.${refine.error}`, { defaultValue: t('library.src.refineFailed') })}</p>}
      </div>
    )}
    {refine.isOpen && !refine.standing && preview && (preview.mode !== 'skipped' || override) && (
      <div className="lconsent" data-testid="v85-refine-consent">
        <p>{t('library.src.refineConsent', {
          title: preview.title || page.title,
          provider: providerName(preview.provider) || '—',
          chain: (preview.chain || []).map(modelName).filter(Boolean).join(t('library.listSep')) || modelName(preview.model) || '—',
          calls: override ? preview.override_calls ?? preview.calls : preview.calls,
        })}</p>
        <label className="tg">
          <Checkbox checked={refine.agree} onChange={refine.setAgree} data-testid="v85-refine-agree" />
          {t('library.src.refineAgree')}
        </label>
        {refine.error && <p className="lerr" role="alert">{t(`library.src.refineError.${refine.error}`, { defaultValue: t('library.src.refineFailed') })}</p>}
        <div className="opts">
          <Button variant="primary" data-testid="v85-refine-send"
            disabled={!refine.agree || refine.busy || !(override ? preview.provider && preview.windows : preview.ok)}
            onClick={refine.send}>{t('library.src.refineSend')}</Button>
          <Button variant="text" onClick={refine.close} disabled={refine.busy}>{t('library.cancel')}</Button>
        </div>
      </div>
    )}
    {result?.stale && (
      <div className="lstale" data-testid="v85-refined-stale">
        <p role="status">{t('library.src.refineStale')}</p>
        <div className="opts">
          <Button data-testid="v85-refined-again" disabled={refine.busy} onClick={refine.open}>{t('library.src.reRefine')}</Button>
          <RemoveRefined id={result.id} onRemoved={refine.removed} />
        </div>
      </div>
    )}
    {result?.partial && <p className="why" role="status">{t('library.src.refinePartial')}</p>}
  </>
}

function ActivateSection({ page, onActivated }: { page: LibraryPage; onActivated: () => void }) {
  const { t } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const run = stagedRunId(page.id)
  if (!run) return null
  const activate = async () => {
    setBusy(true); setFailed(false)
    try { await runtimeActivateStaged(run); onActivated() } catch { setFailed(true) } finally { setBusy(false) }
  }
  return (
    <section className="sec" data-testid="v85-activate">
      <h3>{t('library.src.activate')}</h3>
      <p className="lnone">{t('library.src.stagedNote')}</p>
      <div className="opts"><Button data-testid="v85-activate-open" disabled={busy} onClick={() => void activate()}>{t('library.src.activateThis')}</Button></div>
      {failed && <p className="lerr" role="alert">{t('library.src.activateFailed')}</p>}
    </section>
  )
}

function AutoGrowthState({ page, onRetried }: { page: LibraryPage; onRetried: () => void }) {
  const { t, i18n } = useTranslation('saiShell')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const auto = page.auto_growth
  if (!auto) return null
  const retry = async () => {
    setBusy(true); setFailed(false)
    try { await runtimeAutoGrowthRetry(page.id); onRetried() } catch { setFailed(true) } finally { setBusy(false) }
  }
  const stuck = [auto.growth, auto.refine].some((s) => s.state === 'uncertain' || s.state === 'failed')
  return (
    <div data-testid="v85-auto">
      {(['growth', 'refine'] as const).map((step) => {
        const { state, reason, until } = auto[step]
        if (state === null && reason === null) return null
        return (
          <p key={step} className="why" data-testid={`v85-auto-${step}`} data-state={state ?? 'none'} data-reason={reason ?? ''}>
            {t(`autoGrowth.step.${step}`)}{t(`autoGrowth.state.${state ?? 'none'}`)}
            {reason && ` ${autoGrowthReason(t, i18n.language, { reason, until })}`}
          </p>
        )
      })}
      {stuck && <div className="opts"><Button data-testid="v85-auto-retry" disabled={busy} onClick={() => void retry()}>{t('autoGrowth.retry')}</Button></div>}
      {failed && <p className="lerr" role="alert">{t('autoGrowth.retryFailed')}</p>}
    </div>
  )
}
