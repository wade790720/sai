import { useEffect, useRef, useState } from 'react'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import { runtimeProviderChain, type ControlCenter, type ProviderCard } from '../../lib/runtimeApi'
import { notSavedReason, useSettingsCopy } from './settingsCopy'
import { TONE_BADGE, providerStatus } from './statusLanguage'

const BILLING: Record<string, string> = {
  subscription: '訂閱',
  free: '免費額度',
  paid: '按量付費',
  local: '本機',
}

export const PINNED_HINT = 'ChatGPT 訂閱開啟時固定排第一，先用訂閱回答。'

/** Save a whole chain: the order of `cards`, and which may stand in as fallback.
 *  A row pinned first has no place to save: the order is that of the others. */
export function saveChain(cards: ProviderCard[]): Promise<ControlCenter> {
  return runtimeProviderChain({
    order: cards.filter((c) => !c.pinned_first).map((c) => c.id),
    fallback: Object.fromEntries(cards.map((c) => [c.id, c.fallback !== false])),
  })
}

/** `cards` with the row at `from` moved to `to`; null when the move goes nowhere
 *  or would move a row pinned first, or put another row above it. */
export function moved(cards: ProviderCard[], from: number, to: number): ProviderCard[] | null {
  if (from === to || to < 0 || to >= cards.length) return null
  if (cards[from]?.pinned_first || cards[to].pinned_first) return null
  const next = [...cards]
  const [row] = next.splice(from, 1)
  next.splice(to, 0, row)
  return next
}

/** The Owner's provider order: Sai tries the providers top to bottom.
 *  Drag a row to reorder; the change saves at once. 編輯 opens the provider. */
export function ChainOrder({ view, onView, onEdit }: {
  view: ControlCenter
  onView: (v: ControlCenter) => void
  onEdit: (card: ProviderCard) => void
}) {
  const copy = useSettingsCopy()
  const [rows, setRows] = useState<ProviderCard[]>(view.providers)
  const [dragging, setDragging] = useState<number | null>(null)
  const dragFrom = useRef<number | null>(null)  // a ref: drop must see the index even before a re-render
  const [error, setError] = useState<string | null>(null)
  useEffect(() => setRows(view.providers), [view.providers])

  async function move(from: number, to: number) {
    const next = moved(rows, from, to)
    if (!next) return
    const previous = rows
    setRows(next)
    setError(null)
    try {
      onView(await saveChain(next))
    } catch (e) {
      setRows(previous)
      setError(copy(notSavedReason(e) ?? '順序沒有存成功，請再試一次。'))
    }
  }

  const label = (c: ProviderCard) => (c.kind === 'local' ? copy('本機模型') : c.label)

  return (
    <div className="sai-chain">
      <p className="sai-engines__label">{copy('模型鏈順序')}</p>
      <p className="sai-chain__hint">{copy('Sai 由上往下試。拖拉調整順序；沒開「可以當備援」的供應商，只在排第一時使用。')}</p>
      {rows.some((c) => c.pinned_first) && <p className="sai-chain__hint">{copy(PINNED_HINT)}</p>}
      <ol className="sai-chain__list">
        {rows.map((c, i) => {
          const status = providerStatus(c)
          return (
            <li
              key={c.id}
              data-id={c.id}
              className={`sai-chain__row${c.enabled ? '' : ' is-off'}${c.pinned_first ? ' is-pinned' : ''}${dragging === i ? ' is-dragging' : ''}`}
              draggable={!c.pinned_first}
              onDragStart={(e) => { dragFrom.current = i; setDragging(i); e.dataTransfer?.setData('text/plain', c.id) }}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => { e.preventDefault(); if (dragFrom.current !== null) void move(dragFrom.current, i); dragFrom.current = null; setDragging(null) }}
              onDragEnd={() => { dragFrom.current = null; setDragging(null) }}
            >
              <span className="sai-chain__grip" aria-hidden="true">⋮⋮</span>
              <span className="sai-chain__pos">{i + 1}</span>
              <strong className="sai-chain__name">{label(c)}</strong>
              {c.billing && <Badge>{copy(BILLING[c.billing] ?? c.billing)}</Badge>}
              <Badge tone={TONE_BADGE[status.tone]} className="sai-chain__status" data-testid="provider-status">{copy(status.text)}</Badge>
              <Button onClick={() => onEdit(c)} aria-label={`${copy('編輯')} ${label(c)}`}>{copy('編輯')}</Button>
            </li>
          )
        })}
      </ol>
      {error && <p className="sai-engines__inline-err" role="alert">{error}</p>}
    </div>
  )
}
