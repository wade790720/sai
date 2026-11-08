import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { SelfDocItem } from '../../../lib/runtimeApi'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { useToast } from '../shell/Toast'
import { Evidence } from './Evidence'
import { localDate } from './model'
import { focusAfter, moveFocus, personalContextSource, reviewKey, type ReviewGroup, type ReviewSource } from './review'
import '../growth/growth.css'
import './selfDocument.css'

type Draft = { id: string; title: string; content: string }
const idsOf = (groups: ReviewGroup[]) => groups.flatMap((g) => g.items.map((i) => i.id))

/** An import's own words for where the item came from, or null: the item is not from an import. */
function importOrigin(item: SelfDocItem): { month: string | null } | null {
  const path = item.metadata?.collection_path
  const signals = item.metadata?.signals
  if (item.metadata?.source !== 'collection_intake' || !Array.isArray(signals) || !signals.includes('instagram_export')) return null
  return { month: typeof path === 'string' ? /(\d{4}-\d{2})\.md$/.exec(path)?.[1] ?? null : null }
}

/**
 * PC-REVIEW-001 審查推測: every Personal Context CANDIDATE on one page.
 * Only the person's own action changes an item: leaving the page confirms nothing (沉默不是確認).
 */
export function ReviewView({ onClose, onDocument, source = personalContextSource }: { onClose?: () => void; onDocument?: () => void; source?: ReviewSource }) {
  const { t } = useTranslation('saiSelf')
  const { t: ts } = useTranslation('saiShell')
  const toast = useToast()
  const [groups, setGroups] = useState<ReviewGroup[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [focus, setFocus] = useState<string | null>(null)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [draft, setDraft] = useState<Draft | null>(null)
  const [busy, setBusy] = useState(false)
  const [actionFailed, setActionFailed] = useState(false)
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
      setActionFailed(false)
      setPicked((p) => { const n = new Set(p); n.delete(id); return n })
      toast(t(done))
      return true
    } catch {
      toast(t('review.failed'))
      setActionFailed(true)
      return false
    } finally {
      setBusy(false)
    }
  }
  const confirm = (id: string) => act(id, () => source.confirm(id), 'review.confirmed')
  const reject = (id: string) => act(id, () => source.reject(id), 'review.rejected')
  const putAway = (id: string) => act(id, () => source.putAway(id), 'review.putAwayDone')
  const startRewrite = (item: SelfDocItem) => setDraft({ id: item.id, title: item.title, content: item.content })
  const saveRewrite = async (d: Draft, old: SelfDocItem) => {
    const title = d.title.trim()
    const ok = await act(d.id, () => source.correct(d.id, d.content.trim(), title && title !== old.title ? title : undefined), 'review.rewritten')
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

  // Keyboard: ↑ ↓ move, Y confirm, N not me, E rewrite. Off while a rewrite form is open or an action runs.
  const keyRef = useRef<(e: KeyboardEvent) => void>(() => undefined)
  useEffect(() => {
    keyRef.current = (e) => {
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
  })
  useEffect(() => {
    const on = (e: KeyboardEvent) => keyRef.current(e)
    window.addEventListener('keydown', on)
    return () => window.removeEventListener('keydown', on)
  }, [])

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
    <div className="sn-g sn-self sn-rv" style={{ ['--ce' as string]: pal.memory }}>
      <header className="sn-g-head sn-self-head">
        <div>
          <h1>{t('review.title')}</h1>
          <p>{t('review.subtitle')}</p>
        </div>
        <div className="sn-g-actions">
          {onDocument && <button type="button" onClick={onDocument}>{t('review.toDocument')}</button>}
          {onClose && <button type="button" onClick={onClose} aria-label={t('close')}>×</button>}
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
            <input type="checkbox" checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(ids))} />
            {t('review.pickAll', { count: ids.length })}
          </label>
          <div className="sn-g-actions">
            <button type="button" className="primary" disabled={busy || picked.size === 0} onClick={() => void confirmPicked()}>
              {t('review.confirmPicked', { count: picked.size })}
            </button>
          </div>
          <p className="sn-g-note">{t('review.keys')}</p>
        </div>
      )}

      {actionFailed && <p className="sn-g-empty" role="alert">{t('review.failed')}</p>}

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
                      onSubmit={(e) => { e.preventDefault(); void saveRewrite(draft, item) }}
                      onKeyDown={(e) => { if (e.key === 'Escape') setDraft(null) }}
                    >
                      <label className="sn-self-field">{t('item.titleField')}
                        <input className="sn-self-input" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
                      </label>
                      <label className="sn-self-field">{t('item.contentField')}
                        <textarea className="sn-self-input" rows={3} autoFocus value={draft.content} onChange={(e) => setDraft({ ...draft, content: e.target.value })} />
                      </label>
                      <p className="sn-g-note">{t('review.rewriteNote')}</p>
                      <div className="sn-g-actions">
                        <button type="submit" className="primary" disabled={busy || !draft.content.trim()}>{t('review.saveRewrite')}</button>
                        <button type="button" onClick={() => setDraft(null)}>{t('item.cancel')}</button>
                      </div>
                    </form>
                  ) : (
                    <div className="sn-rv-row">
                      <input
                        type="checkbox"
                        checked={picked.has(item.id)}
                        aria-label={t('review.pick', { title: item.title })}
                        onChange={() => setPicked((p) => { const n = new Set(p); if (n.has(item.id)) n.delete(item.id); else n.add(item.id); return n })}
                      />
                      <div className="sn-rv-body">
                        <b>{item.title}</b>
                        {item.content && item.content !== item.title && <p>{item.content}</p>}
                        <Evidence source={item.source} />
                        <ItemOrigin item={item} />
                        <div className="sn-g-actions">
                          <button type="button" className="primary" disabled={busy} onClick={() => void confirm(item.id)}>{t('review.confirm')} <kbd>Y</kbd></button>
                          <button type="button" disabled={busy} onClick={() => startRewrite(item)}>{t('review.rewrite')} <kbd>E</kbd></button>
                          <button type="button" disabled={busy} onClick={() => void reject(item.id)}>{t('review.notMe')} <kbd>N</kbd></button>
                          <button type="button" disabled={busy} onClick={() => void putAway(item.id)}>{t('review.putAway')}</button>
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
function ItemOrigin({ item }: { item: SelfDocItem }) {
  const { t } = useTranslation('saiSelf')
  const from = importOrigin(item)
  return (
    <p className="sn-g-meta sn-self-ev">
      {from && `${from.month ? t('review.fromInstagramMonth', { month: from.month }) : t('review.fromInstagram')} · `}
      {item.created_at && t('review.createdAt', { date: localDate(item.created_at) })}
    </p>
  )
}
