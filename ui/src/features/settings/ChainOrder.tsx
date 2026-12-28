import { useRef, useState } from 'react'
import { Badge } from '../../components/Badge'
import { Button } from '../../components/Button'
import type { ControlCenter, ProviderCard } from '../../lib/runtimeApi'
import { moved, saveChain } from './chain'
import { notSavedReason, useSettingsCopy } from './settingsCopy'
import { TONE_BADGE, providerStatus } from './statusLanguage'
import { providerName } from '../../lib/engineName'

const BILLING: Record<string, string> = {
  subscription: '訂閱',
  free: '免費額度',
  paid: '按量付費',
  local: '本機',
}

export function ChainOrder({ view, onView, onEdit }: {
  view: ControlCenter
  onView: (v: ControlCenter) => void
  onEdit: (card: ProviderCard) => void
}) {
  const copy = useSettingsCopy()
  const [pending, setPending] = useState<ProviderCard[] | null>(null)
  const rows = pending ?? view.providers
  const [dragging, setDragging] = useState<number | null>(null)
  const dragFrom = useRef<number | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function move(from: number, to: number) {
    const next = moved(rows, from, to)
    if (!next) return
    setPending(next)
    setError(null)
    try {
      onView(await saveChain(next))
    } catch (e) {
      setError(copy(notSavedReason(e) ?? '順序沒有存成功，請再試一次。'))
    } finally {
      setPending(null)
    }
  }

  const label = (c: ProviderCard) => providerName(c.id, c.label, c.model, c.local)

  return (
    <div className="sai-chain">
      <p className="sai-engines__label">{copy('模型鏈順序')}</p>
      <p className="sai-chain__hint">{copy('Sai 由上往下試。拖拉調整順序；沒開「可以當備援」的供應商，只在排第一時使用。')}</p>
      <ol className="sai-chain__list">
        {rows.map((c, i) => {
          const status = providerStatus(c)
          return (
            // Dragging is the pointer's way to reorder; 上移 and 下移 behind 編輯 do the same for the keyboard.
            <li key={c.id}>
              <div
                role="presentation"
                data-id={c.id}
                className={`sai-chain__row${c.enabled ? '' : ' is-off'}${dragging === i ? ' is-dragging' : ''}`}
                draggable
                onDragStart={(e) => { dragFrom.current = i; setDragging(i); e.dataTransfer?.setData('text/plain', c.id) }}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); if (dragFrom.current !== null) void move(dragFrom.current, i); dragFrom.current = null; setDragging(null) }}
                onDragEnd={() => { dragFrom.current = null; setDragging(null) }}
              >
                <span className="sai-chain__grip" aria-hidden="true">⋮⋮</span>
                <span className="sai-chain__pos">{i + 1}</span>
                <strong className="sai-chain__name">{label(c)}</strong>
                {c.billing && (c.billing !== 'local' || c.local) && <Badge>{copy(BILLING[c.billing] ?? c.billing)}</Badge>}
                <Badge tone={TONE_BADGE[status.tone]} className="sai-chain__status" data-testid="provider-status">{copy(status.text)}</Badge>
                <Button onClick={() => onEdit(c)} aria-label={`${copy('編輯')} ${label(c)}`}>{copy('編輯')}</Button>
              </div>
            </li>
          )
        })}
      </ol>
      {error && <p className="sai-engines__inline-err" role="alert">{error}</p>}
    </div>
  )
}
