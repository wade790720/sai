import { useEffect, useId, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { runtimeDailySources, type DailyPickSource, type DailySource } from '../../../lib/runtimeApi'
import { filterSources, itemText, MAX_ITEM_TEXT } from './model'

/** `onSave` answers null when saved, else the saiDaily i18n key that says why not. */
type Save = (text: string) => Promise<string | null>

/** Inline edit of one item's text. Enter saves, Esc cancels (and does not close the island). */
export function ItemTextEditor({ initial, onSave, onCancel }: { initial: string; onSave: Save; onCancel: () => void }) {
  const { t } = useTranslation('saiDaily')
  const [value, setValue] = useState(initial)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const save = async () => {
    const text = itemText(value)
    if (!text) { setErr('edit.empty'); return }
    if (text === initial) { onCancel(); return }
    setBusy(true)
    const key = await onSave(text)
    setBusy(false)
    setErr(key)
  }
  return (
    <span className="txt sn-d-edit">
      <input
        autoFocus
        type="text"
        value={value}
        maxLength={MAX_ITEM_TEXT}
        disabled={busy}
        aria-label={t('edit.label')}
        onChange={(e) => { setValue(e.target.value); setErr(null) }}
        onKeyDown={(e) => {
          if (e.key === 'Enter') { e.preventDefault(); void save() }
          else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel() }
        }}
      />
      {err ? <small className="err" role="alert">{t(err)}</small> : <small>{t('edit.hint')}</small>}
    </span>
  )
}

/** Add an item of the person's own: text plus a project or highlight as its source. A source is required. */
export function AddItemForm({ onAdd, onCancel }: { onAdd: (text: string, source: DailySource) => Promise<string | null>; onCancel: () => void }) {
  const { t } = useTranslation('saiDaily')
  const [sources, setSources] = useState<DailyPickSource[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [text, setText] = useState('')
  const [source, setSource] = useState<DailyPickSource | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    void runtimeDailySources().then(setSources, () => setLoadFailed(true))
  }, [])

  const add = async () => {
    const clean = itemText(text)
    if (!clean) { setErr('edit.empty'); return }
    if (!source) { setErr('add.needSource'); return }
    setBusy(true)
    const key = await onAdd(clean, { kind: source.kind, ref: source.ref })
    setBusy(false)
    setErr(key)
  }
  const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onCancel() } }

  return (
    <div className="sn-d-add" role="group" aria-label={t('island.addItem')} onKeyDown={esc}>
      <input
        autoFocus
        type="text"
        value={text}
        maxLength={MAX_ITEM_TEXT}
        placeholder={t('add.text')}
        aria-label={t('add.text')}
        onChange={(e) => { setText(e.target.value); setErr(null) }}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); void add() } }}
      />
      {loadFailed ? <p className="sn-d-line err" role="alert">{t('add.loadFailed')}</p>
        : sources === null ? <p className="sn-d-line">{t('add.loading')}</p>
        : sources.length === 0 ? <p className="sn-d-line">{t('add.noSources')}</p>
        : <SourcePicker sources={sources} value={source} onChange={(s) => { setSource(s); setErr(null) }} />}
      {err && <p className="sn-d-line err" role="alert">{t(err)}</p>}
      <div className="sn-d-actions">
        <button type="button" className="primary" onClick={() => void add()} disabled={busy || !sources?.length}>{t('add.save')}</button>
        <button type="button" onClick={onCancel}>{t('add.cancel')}</button>
      </div>
    </div>
  )
}

/** Searchable source picker, grouped into projects and highlights (same pattern as the highlight filing picker). */
function SourcePicker({ sources, value, onChange }: { sources: DailyPickSource[]; value: DailyPickSource | null; onChange: (s: DailyPickSource) => void }) {
  const { t } = useTranslation('saiDaily')
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const id = useId()
  const { projects, highlights } = filterSources(sources, query)
  const rows = [...projects, ...highlights]
  const pick = (s: DailyPickSource) => { onChange(s); setOpen(false); setQuery(''); setActive(0) }
  const group = (head: string, list: DailyPickSource[]) => list.length > 0 && (
    <div role="group" aria-label={head}>
      <div role="presentation" className="p-head">{head}</div>
      {list.map((s) => {
        const i = rows.indexOf(s)
        return (
          <div
            key={`${s.kind}:${s.ref}`}
            id={`${id}-${i}`}
            role="option"
            aria-selected={value?.ref === s.ref && value.kind === s.kind}
            className={`p-opt${i === active ? ' on' : ''}`}
            onMouseDown={(e) => e.preventDefault()}
            onMouseEnter={() => setActive(i)}
            onClick={() => pick(s)}
          >
            <span className="p-label">{s.kind === 'EXCERPT' ? `“${s.label}”` : s.label}</span>
          </div>
        )
      })}
    </div>
  )

  return (
    <div className="sn-d-pick">
      <button type="button" className="p-trigger" aria-haspopup="listbox" aria-expanded={open} aria-label={`${t('add.source')}: ${value ? value.label : t('add.pick')}`} onClick={() => setOpen((o) => !o)}>
        {value && <b className="chip">{t(`source.${value.kind}`)}</b>}
        <span className="p-value">{value ? value.label : t('add.pick')}</span>
        <span className="p-caret" aria-hidden>▾</span>
      </button>
      {open && (
        <div className="p-panel">
          <input
            autoFocus
            type="text"
            role="combobox"
            aria-expanded
            aria-controls={`${id}-list`}
            aria-autocomplete="list"
            aria-activedescendant={rows[active] ? `${id}-${active}` : undefined}
            aria-label={t('add.search')}
            placeholder={t('add.search')}
            value={query}
            onChange={(e) => { setQuery(e.target.value); setActive(0) }}
            onKeyDown={(e) => {
              if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && rows.length) {
                e.preventDefault()
                setActive((a) => (a + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length)
              } else if (e.key === 'Enter') {
                e.preventDefault()
                e.stopPropagation()
                if (rows[active]) pick(rows[active])
              } else if (e.key === 'Escape') {
                // Closes the picker only, not the form around it.
                e.preventDefault()
                e.stopPropagation()
                setOpen(false)
              }
            }}
          />
          <div id={`${id}-list`} role="listbox" aria-label={t('add.source')} className="p-list">
            {group(t('add.projects'), projects)}
            {group(t('add.highlights'), highlights)}
          </div>
          {rows.length === 0 && <p className="p-none">{t('add.noMatch')}</p>}
        </div>
      )}
    </div>
  )
}
