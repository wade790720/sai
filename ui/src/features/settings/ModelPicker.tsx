/**
 * Model picker for an AI engine (RUNTIME-SETTINGS-MODELS-002).
 *
 * The native <select> popup is drawn by the OS and cannot be themed, and it
 * cannot say which models work. Each row here carries what Sai actually
 * observed for that route (provider + model): a successful call, a quota the
 * provider refused, a model it no longer serves — or nothing yet. Sai cannot
 * see a console's free-quota table; it learns a model's state the first time a
 * call (or 「測試連線」) meets it, and remembers it across restarts.
 */

import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useClickOutside, usePopStyle } from '../../components/Listbox'
import type { RouteState, TrackedUsage } from '../../lib/runtimeApi'
import { humanStatus, statusTone } from './statusLanguage'
import { useSettingsCopy } from './settingsCopy'
import './model-picker.css'

type Tone = 'ok' | 'warn' | 'bad' | 'muted'

/** name: shown instead of id, for a row whose id says nothing ("" = the CLI's own default). */
export type PickerModel = { id: string; tone: Tone; label: string; note?: string; name?: string }

const GROUPS: { tone: Tone[]; title: string }[] = [
  { tone: ['ok'], title: '可用' },
  { tone: ['muted'], title: '尚未檢查' },
  { tone: ['warn', 'bad'], title: '無法使用' },
]

/** One row's status, from observed route health, tracked quota and the live list. */
export function describeModel(
  id: string,
  routes: RouteState[],
  tracked: Record<string, TrackedUsage> | undefined,
  retired: boolean,
): PickerModel {
  if (retired) return { id, tone: 'bad', label: '已不提供' }
  const t = tracked?.[id]
  if (t?.exhausted) return { id, tone: 'warn', label: '追蹤額度已用完' }
  const route = routes.find((r) => r.model === id)
  if (!route || route.health === 'UNKNOWN') return { id, tone: 'muted', label: '尚未檢查' }
  const tone = statusTone(route.health, route)
  const notes: string[] = []
  if (tone === 'ok' && route.last_latency_ms) notes.push(`${Math.round(route.last_latency_ms)} ms`)
  if (t) notes.push(`剩 ${Math.round(t.percent_remaining)}%`)
  return { id, tone: tone === 'muted' ? 'warn' : tone, label: humanStatus(route.health, route), note: notes.join(' · ') || undefined }
}

export function ModelPicker({
  value,
  models,
  onChange,
  label = '模型',
  placement = 'down',
  popWidth = 0,
  foot,
}: {
  value: string
  models: PickerModel[]
  onChange: (id: string) => void
  label?: string
  /** 'up' for a picker at the bottom of the screen (Home's View strip). */
  placement?: 'down' | 'up'
  /** The list's least width, when the trigger is narrower (Home's View strip). */
  popWidth?: number
  /** null hides the footer; Home saves without a test, so the 測試連線 hint does not apply there. */
  foot?: string | null
}) {
  const copy = useSettingsCopy()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const root = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const pop = useRef<HTMLDivElement>(null)
  const popStyle = usePopStyle(open, root, placement, popWidth)
  useClickOutside(open, [root, pop], () => setOpen(false))
  const listId = useId()
  const current = models.find((m) => m.id === value)

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase()
    const shown = q ? models.filter((m) => m.id.toLowerCase().includes(q)) : models
    return GROUPS.map((g) => ({ ...g, items: shown.filter((m) => g.tone.includes(m.tone)) })).filter(
      (g) => g.items.length,
    )
  }, [models, query])
  const flat = useMemo(() => groups.flatMap((g) => g.items), [groups])

  useEffect(() => {
    if (!open) return
    const i = flat.findIndex((m) => m.id === value)
    setActive(i >= 0 ? i : 0)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when opening / filtering
  }, [open, query])

  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active, open])

  const pick = (id: string) => {
    onChange(id)
    setOpen(false)
    setQuery('')
  }

  const onKey = (e: React.KeyboardEvent) => {
    if (!open) {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
        e.preventDefault()
        setOpen(true)
      }
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      setOpen(false)
    } else if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((i) => Math.min(flat.length - 1, i + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((i) => Math.max(0, i - 1))
    } else if (e.key === 'Enter' && flat[active]) {
      e.preventDefault()
      pick(flat[active].id)
    }
  }

  let index = -1
  return (
    <div className="sai-picker" ref={root} onKeyDown={onKey}>
      <button
        type="button"
        className={`sai-picker__trigger${open ? ' is-open' : ''}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-label={label}
        onClick={() => setOpen((o) => !o)}
      >
        <span className={`sai-picker__dot is-${current?.tone ?? 'muted'}`} aria-hidden />
        <span className="sai-picker__id">{current?.name ? copy(current.name) : value || copy('選擇模型')}</span>
        {current && current.tone !== 'ok' && (
          <span className={`sai-picker__tag is-${current.tone}`}>{copy(current.label)}</span>
        )}
        <svg className="sai-picker__chev" viewBox="0 0 16 16" aria-hidden>
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" />
        </svg>
      </button>

      {open && createPortal(
        <div className="sai-picker__pop is-fixed" ref={pop} style={popStyle}>
          {models.length > 8 && (
            <input
              className="sai-picker__search"
              autoFocus
              value={query}
              spellCheck={false}
              placeholder={`${copy('搜尋模型')} · ${models.length}`}
              aria-label={copy("搜尋模型")}
              onChange={(e) => setQuery(e.target.value)}
            />
          )}
          <div className="sai-picker__list" role="listbox" id={listId} ref={list} aria-label={label}>
            {groups.map((g) => (
              <div key={copy(g.title)} role="group" aria-label={copy(g.title)}>
                <div className="sai-picker__group">
                  {copy(g.title)}
                  <span>{g.items.length}</span>
                </div>
                {g.items.map((m) => {
                  index += 1
                  const i = index
                  return (
                    <div
                      key={m.id}
                      role="option"
                      aria-selected={m.id === value}
                      data-index={i}
                      className={`sai-picker__row${i === active ? ' is-active' : ''}${m.id === value ? ' is-selected' : ''}`}
                      onMouseEnter={() => setActive(i)}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => pick(m.id)}
                    >
                      <span className={`sai-picker__dot is-${m.tone}`} aria-hidden />
                      <span className="sai-picker__id">{m.name ? copy(m.name) : m.id}</span>
                      {m.note && <span className="sai-picker__note">{m.note?.replace(/剩 (\d+)%/, (_, n) => `${n}% ${copy('剩餘')}`)}</span>}
                      <span className={`sai-picker__tag is-${m.tone}`}>{copy(m.label)}</span>
                    </div>
                  )
                })}
              </div>
            ))}
            {!flat.length && <div className="sai-picker__empty">{copy("沒有符合的模型")}</div>}
          </div>
          {foot !== null && (
            <p className="sai-picker__foot">
              {foot ?? copy("狀態來自 Sai 實際呼叫的紀錄。「尚未檢查」的模型，選取後按「測試連線」確認。")}
            </p>
          )}
        </div>,
        document.body,
      )}
    </div>
  )
}
