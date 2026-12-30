import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeClaimAct, runtimeContextImage, runtimeMarkBodyLimit, type ClaimAction, type PortraitSection } from '../../../lib/runtimeApi'
import { MoreHorizontal } from 'lucide-react'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import { Dialog } from '../../../components/Dialog'
import { Checkbox } from '../../../components/Checkbox'
import { Menu } from '../../../components/Menu'
import { Switch } from '../../../components/Switch'
import { Textarea } from '../../../components/Textarea'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../../../components/useToast'
import { claimErrorKey, LAYERS, loadSelfModel, PERIODS, type SelfModel, type Statement } from './claims'
import { Evidence } from './Evidence'
import { ITEM_BADGE, importFolder, itemBadge, localDate, sourceLine, styleHeading, styleReference, styleSourceLine } from './model'
import { focusAfter, importOrigin, moveFocus, reviewKey } from './review'
import { ItemOrigin } from './ItemOrigin'
import { PortraitArticle } from './PortraitArticle'
import { usePortrait } from './usePortrait'
import { AddLimit } from './AddLimit'
import { MarkOldLimits } from './MarkOldLimits'
import { ChangeList, type Act } from './changes'
import '../growth/growth.css'
import './selfDocument.css'

export function SelfModelView({ onStart, onOpenNote, onOpenSettings }: { onStart?: () => void; onOpenNote?: () => void; onOpenSettings?: () => void }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  const toast = useToast()
  const [model, setModel] = useState<SelfModel | null>(null)
  const [failed, setFailed] = useState(false)
  const [showChanges, setShowChanges] = useState(false)
  const [pendingOnly, setPendingOnly] = useState(false)
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const [busy, setBusy] = useState(false)
  const bar = useRef<HTMLDivElement>(null)

  const reload = useCallback(() => loadSelfModel().then((m) => { setModel(m); setFailed(false); return m }, () => { setFailed(true) }), [])
  useEffect(() => { void reload() }, [reload])

  const act: Act = useCallback(async (run, done, fail) => {
    try {
      await run()
      if (done) toast(t(done))
      await reload()
      return true
    } catch (e) {
      toast(t(fail ?? claimErrorKey(e)), 'error')
      await reload()
      return false
    }
  }, [reload, t, toast])

  const pal = PALETTES[readTheme()]
  const portraitHandle = usePortrait(reload)
  const portrait = portraitHandle.state?.portrait ?? null
  const portraitKnown = portraitHandle.state !== null || portraitHandle.failed
  const all = model?.statements
  const cited = useMemo(() => new Set(portrait?.sections.flatMap((s) => s.items) ?? []), [portrait])
  const candidates = useMemo(() => (all ?? []).filter((s) => s.claim.status === 'candidate'), [all])
  const statements = useMemo(() => pendingOnly ? candidates : (all ?? []).filter((s) => !s.item || !cited.has(s.item.id)), [pendingOnly, candidates, all, cited])
  const chosen = candidates.filter((s) => picked.has(s.claim.id))
  const allPicked = candidates.length > 0 && chosen.length === candidates.length
  const togglePick = useCallback((id: string) => {
    if (busy) return
    setPicked((p) => {
      const n = new Set(p)
      if (!n.delete(id)) n.add(id)
      return n
    })
  }, [busy])
  const confirmPicked = async () => {
    // Every button in the rows and the bar is disabled while the batch runs; a focused one would drop focus to body.
    bar.current?.querySelector('input')?.focus()
    setBusy(true)
    let failed = 0
    for (const s of chosen) {
      try { await runtimeClaimAct(s.claim.id, 'confirm', s.claim.version, undefined, s.item?.body_limit_shown) } catch { failed += 1 }
    }
    setPicked(new Set())
    toast(failed ? t('review.batchPartial', { count: chosen.length - failed, failed }) : t('review.batchDone', { count: chosen.length }), failed ? 'error' : undefined)
    const m = await reload()
    setBusy(false)
    if (m && !m.statements.some((s) => s.claim.status === 'candidate')) document.querySelector<HTMLElement>('[data-pending-only]')?.focus()
  }
  const basis = useCallback((section: PortraitSection) => {
    const mine = (all ?? []).filter((s) => s.item && section.items.includes(s.item.id))
    return mine.length > 0 && (
      <div className="sn-portrait-basis">
        <h4>{t('portrait.basisTitle')}</h4>
        <ul className="sn-self-items">{mine.map((s) => <StatementRow key={s.claim.id} statement={s} act={act} />)}</ul>
      </div>
    )
  }, [all, act, t])

  return (
    <div className="sn-g sn-self sn-self-model" style={{ ['--ce' as string]: pal.memory }}>
      <header className="sn-g-head sn-self-head">
        <div>
          <p>{t('model.subtitle')}</p>
        </div>
        {model && (
          <div className="sn-g-actions">
            {(candidates.length > 0 || pendingOnly) && (
              <label className="sn-rv-check">
                <Switch checked={pendingOnly} data-pending-only onChange={(on) => { setPendingOnly(on); setPicked(new Set()) }} />
                {t('model.pendingOnly')}
              </label>
            )}
            <MarkOldLimits act={act} changed={model} />
            <AddLimit act={act} />
            <Button aria-expanded={showChanges} onClick={() => setShowChanges((s) => !s)}>{t('model.changes')}</Button>
          </div>
        )}
      </header>

      {failed && <p className="sn-g-empty" role="alert">{t('loadFailed')}</p>}
      {!model && !failed && <p className="sn-g-empty">{t('loading')}</p>}
      {model && showChanges && <ChangeList changes={model.doc.changes} />}

      {!pendingOnly && <PortraitArticle portrait={portraitHandle} basis={basis} onOpenNote={onOpenNote} onOpenSettings={onOpenSettings} onStart={onStart} />}

      {!pendingOnly && model && portrait && statements.length > 0 && <h2 className="sn-portrait-rest">{t('portrait.otherBasis')}</h2>}

      {pendingOnly && model && (candidates.length === 0 ? <p className="sn-g-empty">{t('review.empty')}</p> : (
        <div className="sn-rv-bar" ref={bar}>
          <label className="sn-rv-check">
            <Checkbox checked={allPicked} aria-disabled={busy || undefined} onChange={() => !busy && setPicked(allPicked ? new Set() : new Set(candidates.map((s) => s.claim.id)))} />
            {t('review.pickAll', { count: candidates.length })}
          </label>
          <div className="sn-g-actions">
            <Button variant="primary" disabled={busy || chosen.length === 0} onClick={() => void confirmPicked()}>{t('review.confirmPicked', { count: chosen.length })}</Button>
          </div>
          <p className="sn-g-note">{t('review.keys')}</p>
        </div>
      ))}

      {model && (pendingOnly || portraitKnown) && statements.length > 0 && LAYERS.map(({ layer, categories }) => {
        const shown = categories.filter((c) => statements.some((s) => s.category === c))
        if (shown.length === 0 && (layer === 'other' || pendingOnly)) return null
        return (
          <section key={layer} className="sn-self-layer" aria-label={t(`model.layer.${layer}`)}>
            <h2>{t(`model.layer.${layer}`)}</h2>
            {shown.length === 0 && <p className="sn-g-empty">{t(`model.layerEmpty.${layer}`)}</p>}
            {shown.map((category) => {
              const mine = statements.filter((s) => s.category === category)
              return (
                <section key={category} className="sn-g-card sn-self-sec" aria-label={ts(`category.${category}`)}>
                  <h3>{ts(`category.${category}`)}</h3>
                  {PERIODS.map((period) => {
                    const at = mine.filter((s) => s.period === period)
                    return at.length > 0 && (
                      <div key={period} className="sn-self-period">
                        <h4>{t(`model.period.${period}`)}</h4>
                        <ul className="sn-self-items">{at.map((s) => <StatementRow key={s.claim.id} statement={s} act={act}
                          pick={pendingOnly ? { picked: picked.has(s.claim.id), toggle: togglePick, busy } : undefined} />)}</ul>
                      </div>
                    )
                  })}
                </section>
              )
            })}
          </section>
        )
      })}
    </div>
  )
}

const reviewRows = (from: HTMLElement) => [...(from.closest('.sn-self-model')?.querySelectorAll<HTMLElement>('[data-review-row]') ?? [])]
const focusRow = (id: string | null) => {
  if (id) document.querySelector<HTMLElement>(`[data-review-row][data-claim-id="${CSS.escape(id)}"]`)?.focus()
}

/** The imported image, small on the card and large in a dialog. A missing file is a sentence, not a broken picture. */
function StyleThumb({ id, title }: { id: string; title: string }) {
  const { t } = useTranslation('saiSelf')
  const [url, setUrl] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  const [open, setOpen] = useState(false)
  useEffect(() => {
    let gone = false
    let objectUrl = ''
    runtimeContextImage(id).then((blob) => {
      if (gone) return
      objectUrl = URL.createObjectURL(blob)
      setUrl(objectUrl)
    }).catch(() => {
      if (!gone) setMissing(true)
    })
    return () => {
      gone = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [id])
  if (missing) return <p className="sn-g-meta">{t('item.styleMissing')}</p>
  if (!url) return null
  return (
    <>
      <Button variant="text" className="sn-self-thumb" aria-label={t('item.styleOpen', { title })} onClick={() => setOpen(true)}>
        <img src={url} alt="" />
      </Button>
      <Dialog open={open} onClose={() => setOpen(false)} title={title} closeLabel={t('item.styleClose')}>
        <img className="sn-self-light" src={url} alt={title} />
      </Dialog>
    </>
  )
}

function StatementRow({ statement: { claim, item }, act, pick }: {
  statement: Statement
  act: Act
  pick?: { picked: boolean; toggle: (id: string) => void; busy: boolean }
}) {
  const { t } = useTranslation('saiSelf')
  const [editing, setEditing] = useState<string | null>(null)
  const run = (action: ClaimAction, done: string, text?: string) =>
    act(() => runtimeClaimAct(claim.id, action, claim.version, text, action === 'confirm' ? item?.body_limit_shown : undefined), done)
  const style = item ? styleReference(item) : null
  const folder = item && (style || !importOrigin(item)) ? importFolder(item) : null
  const heading = style?.generated ? styleHeading(t, style.folder) : claim.text
  const limit = item?.body_limit_shown
  const badge = item ? itemBadge(item) : claim.status === 'candidate' ? 'inferred' : 'confirmed'
  const onKeyDown = (e: KeyboardEvent<HTMLLIElement>) => {
    // Keys from the portalled ⋯ menu or its trigger belong to the menu.
    if (!e.currentTarget.contains(e.target as Node) || (e.target as HTMLElement).closest('[aria-haspopup]')) return
    const k = reviewKey(e)
    if (!k || pick?.busy) return
    e.preventDefault()
    const ids = reviewRows(e.currentTarget).map((r) => r.dataset.claimId ?? '')
    if (k === 'up' || k === 'down') return focusRow(moveFocus(ids, claim.id, k === 'up' ? -1 : 1))
    if (k === 'rewrite') return setEditing(claim.text)
    const next = focusAfter(ids, ids.filter((id) => id !== claim.id), claim.id)
    void run(k, k === 'confirm' ? 'review.confirmed' : 'claim.rejected').then((ok) => ok && setTimeout(() => focusRow(next)))
  }

  if (editing !== null) return (
    <li className="sn-self-item">
      <form onSubmit={(e) => { e.preventDefault(); void run('correct', 'item.corrected', editing.trim()).then((ok) => ok && setEditing(null)) }}>
        <label className="sn-self-field">{t('item.contentField')}
          <Textarea className="sn-self-input" rows={3} autoFocus value={editing} onChange={(e) => setEditing(e.target.value)} />
        </label>
        <div className="sn-g-actions">
          <Button type="submit" variant="primary" disabled={!editing.trim()}>{t('item.save')}</Button>
          <Button variant="text" onClick={() => setEditing(null)}>{t('item.cancel')}</Button>
        </div>
      </form>
    </li>
  )

  return (
    <li className="sn-self-item" data-claim-id={claim.id} {...(pick && { 'data-review-row': '', tabIndex: 0, onKeyDown })}>
      <div className="sn-g-prop-top">
        {pick && <Checkbox checked={pick.picked} aria-disabled={pick.busy || undefined} label={t('review.pick', { title: heading })} onChange={() => pick.toggle(claim.id)} />}
        <b>{heading}</b>
        <Badge {...ITEM_BADGE[badge]}>{t(`item.badge.${badge}`)}</Badge>
        {typeof limit === 'boolean' && <Badge dashed={!limit}>{t(limit ? 'limit.is' : 'limit.isNot')}</Badge>}
      </div>
      {item && style && <StyleThumb id={item.id} title={heading} />}
      {item && (folder !== null ? <p className="sn-g-meta">{styleSourceLine(t, folder)}{item.created_at && ` · ${t('review.createdAt', { date: localDate(item.created_at) })}`}</p>
        : importOrigin(item) ? <ItemOrigin item={item} />
        : <p className="sn-g-meta">{sourceLine(t, item.source)}{item.created_at && ` · ${t('review.createdAt', { date: localDate(item.created_at) })}`}</p>)}
      {item && <Evidence source={item.source} />}
      <div className="sn-g-actions">
        {claim.status === 'candidate' && <Button variant="primary" disabled={pick?.busy} onClick={() => void run('confirm', 'review.confirmed')}>{t('review.confirm')}</Button>}
        {(claim.status === 'candidate' || item?.lifecycle === 'ADMITTED') && (
          <Button disabled={pick?.busy} onClick={() => void run('reject', 'claim.rejected')}>{t('review.notMe')}</Button>
        )}
        <Button disabled={pick?.busy} onClick={() => setEditing(claim.text)}>{t('review.rewrite')}</Button>
        <Menu icon disabled={pick?.busy} label={t('item.actions', { title: heading })} items={[
          { key: 'reject', label: t('review.notMe'), onSelect: () => void run('reject', 'claim.rejected') },
          { key: 'archive', label: t('review.putAway'), onSelect: () => void run('archive', 'item.archived') },
          ...(item ? [{ key: 'limit', label: t(limit ? 'limit.isNot' : 'limit.mark'), onSelect: () => void act(() => runtimeMarkBodyLimit(item.id, !limit), 'limit.marked') }] : []),
        ]}>
          <MoreHorizontal size={16} aria-hidden="true" />
        </Menu>
      </div>
    </li>
  )
}
