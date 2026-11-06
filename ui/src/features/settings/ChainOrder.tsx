import { useEffect, useRef, useState } from 'react'
import { runtimeProviderChain, type ControlCenter, type ProviderCard } from '../../lib/runtimeApi'
import { useSettingsCopy } from './settingsCopy'

const BILLING: Record<string, string> = {
  subscription: '訂閱',
  free: '免費額度',
  paid: '按量付費',
  local: '本機',
}

/** The Owner's provider order: Sai tries the providers top to bottom.
 *  Drag a row, or use ↑ ↓; every change saves at once. */
export function ChainOrder({ view, onView }: { view: ControlCenter; onView: (v: ControlCenter) => void }) {
  const copy = useSettingsCopy()
  const [rows, setRows] = useState<ProviderCard[]>(view.providers)
  const [dragging, setDragging] = useState<number | null>(null)
  const dragFrom = useRef<number | null>(null)  // a ref: drop must see the index even before a re-render
  const [error, setError] = useState<string | null>(null)
  useEffect(() => setRows(view.providers), [view.providers])

  async function save(next: ProviderCard[]) {
    const previous = rows
    setRows(next)
    setError(null)
    try {
      onView(await runtimeProviderChain({
        order: next.map((c) => c.id),
        fallback: Object.fromEntries(next.map((c) => [c.id, c.fallback !== false])),
      }))
    } catch {
      setRows(previous)
      setError(copy('順序沒有存成功，請再試一次。'))
    }
  }

  function move(from: number, to: number) {
    if (from === to || to < 0 || to >= rows.length) return
    const next = [...rows]
    const [row] = next.splice(from, 1)
    next.splice(to, 0, row)
    void save(next)
  }

  const label = (c: ProviderCard) => (c.kind === 'local' ? copy('本機模型') : c.label)

  return (
    <div className="sai-chain">
      <p className="sai-engines__label">{copy('模型鏈順序')}</p>
      <p className="sai-chain__hint">{copy('Sai 由上往下試。拖拉調整順序；沒勾「可以當備援」的供應商，只在排第一時使用。')}</p>
      <ol className="sai-chain__list">
        {rows.map((c, i) => (
          <li
            key={c.id}
            data-id={c.id}
            className={`sai-chain__row${c.enabled ? '' : ' is-off'}${dragging === i ? ' is-dragging' : ''}`}
            draggable
            onDragStart={(e) => { dragFrom.current = i; setDragging(i); e.dataTransfer?.setData('text/plain', c.id) }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); if (dragFrom.current !== null) move(dragFrom.current, i); dragFrom.current = null; setDragging(null) }}
            onDragEnd={() => { dragFrom.current = null; setDragging(null) }}
          >
            <span className="sai-chain__grip" aria-hidden="true">⋮⋮</span>
            <span className="sai-chain__pos">{i + 1}</span>
            <strong className="sai-chain__name">{label(c)}</strong>
            {c.billing && <span className="sai-chain__billing">{copy(BILLING[c.billing] ?? c.billing)}</span>}
            {!c.enabled && <span className="sai-chain__off">{copy('停用')}</span>}
            <label className="sai-chain__fallback">
              <input
                type="checkbox"
                checked={c.fallback !== false}
                onChange={(e) => void save(rows.map((r) => (r.id === c.id ? { ...r, fallback: e.target.checked } : r)))}
              />
              {copy('可以當備援')}
            </label>
            <span className="sai-chain__moves">
              <button type="button" disabled={i === 0} onClick={() => move(i, i - 1)}
                aria-label={`${label(c)} ${copy('上移')}`}>↑</button>
              <button type="button" disabled={i === rows.length - 1} onClick={() => move(i, i + 1)}
                aria-label={`${label(c)} ${copy('下移')}`}>↓</button>
            </span>
          </li>
        ))}
      </ol>
      {error && <p className="sai-engines__inline-err" role="alert">{error}</p>}
    </div>
  )
}
