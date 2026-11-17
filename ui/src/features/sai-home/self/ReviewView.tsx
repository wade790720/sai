import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import type { SelfDocItem } from '../../../lib/runtimeApi'
import { X } from 'lucide-react'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { IconButton } from '../../../components/IconButton'
import { Textarea } from '../../../components/Textarea'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../../../components/Toast'
import { Evidence } from './Evidence'
import { localDate } from './model'
import { claimErrorKey } from './claims'
import { claimsSource, focusAfter, moveFocus, reviewKey, type ReviewGroup, type ReviewSource } from './review'
import '../growth/growth.css'
import './selfDocument.css'

type Draft = { id: string; content: string }
const defaultSource = claimsSource()
const idsOf = (groups: ReviewGroup[]) => groups.flatMap((g) => g.items.map((i) => i.id))

/** An import's own words for where the item came from, or null: the item is not from an import. */
export function importOrigin(item: SelfDocItem): { month: string | null } | null {
  const path = item.metadata?.collection_path
  const signals = item.metadata?.signals
  if (item.metadata?.source !== 'collection_intake' || !Array.isArray(signals) || !signals.includes('instagram_export')) return null
  return { month: typeof path === 'string' ? /(\d{4}-\d{2})\.md$/.exec(path)?.[1] ?? null : null }
}

/**
 * PC-REVIEW-001 審查推測: every Personal Context CANDIDATE on one page.
 * Only the person's own action changes an item: leaving the page confirms nothing (沉默不是確認).
 */
export function ReviewView({ onClose, onDocument, source = defaultSource }: { onClose?: () => void; onDocument?: () => void; source?: ReviewSource }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  const toast = useToast()
  const [groups, setGroups] = useState<ReviewGroup[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [focus, setFocus] = useState<string | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const listRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    const g = await source.load()
    setGroups(g)
    setFailed(false)
    return g
  }, [source])
  useEffect(() => { load().catch(() => setFailed(true)) }, [load])

  const shown = groups ?? []
  const ids = idsOf(shown)
  const current = focus && ids.includes(focus) ? focus : ids[0] ?? null

  /** One action on one item, then reload; focus goes to the item that took its place. */
  const act = async (id: string, run: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await run()
      const before = ids
      const d = await load()
      setFocus(focusAfter(before, idsOf(d), id))
      setActionError(null)
      setPicked((p) => { const n = new Set(p); n.delete(id); return n })
      toast(t(done))
      return true
    } catch (e) {
      setActionError(claimErrorKey(e))
      // The list moved on elsewhere: show what is there now.
      await load().catch(() => undefined)
      return false
    } finally {
      setBusy(false)
    }
  }
  const confirm = (id: string) => act(id, () => source.confirm(id), 'review.confirmed')
  const reject = (id: string) => act(id, () => source.reject(id), 'review.rejected')
  const putAway = (id: string) => act(id, () => source.putAway(id), 'review.putAwayDone')
  const startRewrite = (item: SelfDocItem) => setDraft({ id: item.id, content: item.content })
  const saveRewrite = async (d: Draft) => {
    const ok = await act(d.id, () => source.correct(d.id, d.content.trim()), 'review.rewritten')
    if (ok) setDraft(null)
  }

  const confirmPicked = async () => {
    const chosen = ids.filter((id) => picked.has(id))
    setBusy(true)
    let failures = 0
    for (const id of chosen) {
      try { await source.confirm(id) } catch { failures += 1 }
    }
    try { await load() } catch { setFailed(true) }
    setPicked(new Set())
    setBusy(false)
    toast(failures ? t('review.batchPartial', { count: chosen.length - failures, failed: failures }) : t('review.batchDone', { count: chosen.length }))
  }

  // Keyboard on the view root, so keys act only while focus is inside it: ↑ ↓ move, Y confirm, N 劃掉, E 更正.
  // Off while a 更正 form is open or an action runs.
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (draft || busy || !current) return
    const k = reviewKey(e)
    if (!k) return
    e.preventDefault()
    const item = shown.flatMap((g) => g.items).find((i) => i.id === current)
    if (k === 'up' || k === 'down') setFocus(moveFocus(ids, current, k === 'up' ? -1 : 1))
    else if (k === 'confirm') void confirm(current)
    else if (k === 'reject') void reject(current)
    else if (item) startRewrite(item)
  }

  // Keep the focused row on screen and in the browser's focus, so a screen reader follows it.
  useEffect(() => {
    if (!current || draft) return
    const row = listRef.current?.querySelector<HTMLElement>(`[data-review-id="${CSS.escape(current)}"]`)
    if (row && !row.contains(document.activeElement)) row.focus({ preventScroll: true })
    row?.scrollIntoView({ block: 'nearest' })
  }, [current, draft])

  const pal = PALETTES[readTheme()]
  const allPicked = ids.length > 0 && ids.every((id) => picked.has(id))

  return (
    <div className="sn-g sn-self sn-rv" onKeyDown={onKeyDown} style={{ ['--ce' as string]: pal.memory }}>
      <header className="sn-g-head sn-self-head">
        <div>
          <h1>{t('review.title')}</h1>
          <p>{t('review.subtitle')}</p>
        </div>
        <div className="sn-g-actions">
          {onDocument && <Button onClick={onDocument}>{t('review.toDocument')}</Button>}
          {onClose && <IconButton label={t('close')} onClick={onClose}><X size={16} aria-hidden /></IconButton>}
        </div>
      </header>

      {failed && <p className="sn-g-empty" role="alert">{t('loadFailed')}</p>}
      {!groups && !failed && <p className="sn-g-empty">{t('loading')}</p>}

      {groups && ids.length === 0 && (
        <section className="sn-g-card">
          <p className="sn-g-empty">{t('review.empty')}</p>
        </section>
      )}

      {ids.length > 0 && (
        <div className="sn-rv-bar">
          <label className="sn-rv-check">
            <Checkbox checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(ids))} />
            {t('review.pickAll', { count: ids.length })}
          </label>
          <div className="sn-g-actions">
            <Button variant="primary" disabled={busy || picked.size === 0} onClick={() => void confirmPicked()}>
              {t('review.confirmPicked', { count: picked.size })}
            </Button>
          </div>
          <p className="sn-g-note">{t('review.keys')}</p>
        </div>
      )}

      {actionError && <p className="sn-g-empty" role="alert">{t(actionError)}</p>}

      <div ref={listRef}>
        {shown.map((g) => (
          <section key={g.category} className="sn-g-card sn-self-sec" aria-label={ts(`category.${g.category}`)}>
            <h3>{ts(`category.${g.category}`)}<span className="sn-g-meta"> · {g.items.length}</span></h3>
            <ul className="sn-self-items">
              {g.items.map((item) => (
                <li
                  key={item.id}
                  data-review-id={item.id}
                  tabIndex={-1}
                  aria-current={item.id === current ? 'true' : undefined}
                  className={`sn-self-item sn-rv-item${item.id === current ? ' is-focus' : ''}`}
                  onClick={() => setFocus(item.id)}
                >
                  {draft?.id === item.id ? (
                    <form
                      onSubmit={(e) => { e.preventDefault(); void saveRewrite(draft) }}
                      onKeyDown={(e) => { if (e.key === 'Escape') setDraft(null) }}
                    >
                      <label className="sn-self-field">{t('item.contentField')}
                        <Textarea className="sn-self-input" rows={3} autoFocus value={draft.content} onChange={(e) => setDraft({ ...draft, content: e.target.value })} />
                      </label>
                      <p className="sn-g-note">{t('review.rewriteNote')}</p>
                      <div className="sn-g-actions">
                        <Button type="submit" variant="primary" disabled={busy || !draft.content.trim()}>{t('review.saveRewrite')}</Button>
                        <Button variant="text" onClick={() => setDraft(null)}>{t('item.cancel')}</Button>
                      </div>
                    </form>
                  ) : (
                    <div className="sn-rv-row">
                      <Checkbox
                        checked={picked.has(item.id)}
                        label={t('review.pick', { title: item.title })}
                        onChange={() => setPicked((p) => { const n = new Set(p); if (n.has(item.id)) n.delete(item.id); else n.add(item.id); return n })}
                      />
                      <div className="sn-rv-body">
                        <b>{item.title}</b>
                        {item.content && item.content !== item.title && <p>{item.content}</p>}
                        <Evidence source={item.source} />
                        <ItemOrigin item={item} />
                        <div className="sn-g-actions">
                          <Button variant="primary" disabled={busy} onClick={() => void confirm(item.id)}>{t('review.confirm')} <kbd>Y</kbd></Button>
                          <Button disabled={busy} onClick={() => startRewrite(item)}>{t('review.rewrite')} <kbd>E</kbd></Button>
                          <Button disabled={busy} onClick={() => void reject(item.id)}>{t('review.notMe')} <kbd>N</kbd></Button>
                          <Button disabled={busy} onClick={() => void putAway(item.id)}>{t('review.putAway')}</Button>
                        </div>
                      </div>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  )
}

/** When Sai wrote the item down, and the import it came from. The confidence number is never shown (a count is not confidence). */
export function ItemOrigin({ item }: { item: SelfDocItem }) {
  const { t } = useTranslation('saiSelf')
  const from = importOrigin(item)
  return (
    <p className="sn-g-meta sn-self-ev">
      {from && `${from.month ? t('review.fromInstagramMonth', { month: from.month }) : t('review.fromInstagram')} · `}
      {item.created_at && t('review.createdAt', { date: localDate(item.created_at) })}
    </p>
  )
}
