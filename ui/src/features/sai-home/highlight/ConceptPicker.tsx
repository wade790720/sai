import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useHighlights } from './HighlightStore'
import { pickerRows, recentConcepts, type ConceptOption, type PickRow } from './model'

/**
 * File under: a searchable picker instead of a long <select>. Unfiled first,
 * then Sai's suggestion, then recently used; typing searches every concept.
 * Concepts the person has not confirmed say "Sai's guess".
 */
export function ConceptPicker({ value, current, suggestion, disabled, onChange }: {
  value: string | null
  /** What `value` is, when it is not in the concept list (a filed concept that is gone). */
  current?: ConceptOption | null
  suggestion?: ConceptOption | null
  disabled?: boolean
  onChange: (id: string | null) => void
}) {
  const { t } = useTranslation('saiHighlight')
  const { items, concepts } = useHighlights()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const wrap = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const id = useId()
  const recent = useMemo(() => recentConcepts(items, concepts), [items, concepts])
  const rows = useMemo(() => pickerRows({ concepts, suggestion: suggestion ?? null, recent, query }), [concepts, suggestion, recent, query])
  // Consecutive rows that share a heading: Unfiled and Sai's suggestion, Recently used, each domain of the matches.
  const sections: { head: string; rows: PickRow[] }[] = []
  for (const row of rows) {
    const head = row.kind === 'recent' ? t('filing.recent') : row.kind === 'match' ? row.group ?? t('filing.matches') : ''
    const last = sections[sections.length - 1]
    if (last && last.head === head && (last.rows[0].kind === 'match') === (row.kind === 'match')) last.rows.push(row)
    else sections.push({ head, rows: [row] })
  }
  const known = value ? concepts.find((c) => c.id === value) ?? (suggestion?.id === value ? suggestion : null) ?? current : null

  const close = (refocus: boolean) => {
    setOpen(false)
    setQuery('')
    setActive(0)
    if (refocus) trigger.current?.focus()
  }
  const pick = (row: PickRow) => {
    onChange(row.id)
    close(true)
  }
  const labelOf = (row: PickRow) => (row.kind === 'unfiled' ? t('filing.unfiledLater') : row.label)
  const guess = (c: { confirmed: boolean } | null | undefined) => c && !c.confirmed && <span className="p-guess">{t('filing.guess')}</span>

  return (
    <div
      ref={wrap}
      className="sn-hl-pick"
      onBlur={(e) => { if (open && !wrap.current?.contains(e.relatedTarget as Node)) close(false) }}
    >
      <button ref={trigger} type="button" className="p-trigger" disabled={disabled} aria-haspopup="listbox" aria-expanded={open} onClick={() => (open ? close(false) : setOpen(true))}>
        <span className="p-value">{known ? known.label : value ? t('filing.unknown') : t('filing.unfiledLater')}</span>
        {value && value === suggestion?.id && <span className="p-sai">{t('filing.saiTag')}</span>}
        {guess(known)}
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
            aria-label={t('filing.search')}
            placeholder={t('filing.search')}
            value={query}
            onChange={(e) => { setQuery(e.target.value); setActive(0) }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                e.preventDefault()
                const step = e.key === 'ArrowDown' ? 1 : -1
                setActive((a) => (a + step + rows.length) % rows.length)
              } else if (e.key === 'Enter') {
                e.preventDefault()
                e.stopPropagation()
                if (rows[active]) pick(rows[active])
              } else if (e.key === 'Escape') {
                // Closes the picker only, not the note around it.
                e.preventDefault()
                e.stopPropagation()
                close(true)
              }
            }}
          />
          <div id={`${id}-list`} role="listbox" aria-label={t('filing.label')} className="p-list">
            {sections.map((sec) => (
              <div key={sec.rows[0].key} role="group" aria-labelledby={sec.head ? `${id}-g-${sec.rows[0].key}` : undefined}>
                {sec.head && <div id={`${id}-g-${sec.rows[0].key}`} role="presentation" className="p-head">{sec.head}</div>}
                {sec.rows.map((row) => {
                  const i = rows.indexOf(row)
                  return (
                    <div
                      key={row.key}
                      id={`${id}-${i}`}
                      role="option"
                      aria-selected={row.id === value}
                      className={`p-opt${i === active ? ' on' : ''}${row.id === value ? ' sel' : ''}`}
                      onMouseDown={(e) => e.preventDefault()}
                      onMouseEnter={() => setActive(i)}
                      onClick={() => pick(row)}
                    >
                      <span className="p-label">{labelOf(row)}</span>
                      {row.kind === 'sai' && <span className="p-sai">{t('filing.saiTag')}</span>}
                      {row.kind !== 'unfiled' && guess(row)}
                    </div>
                  )
                })}
              </div>
            ))}
          </div>
          {query && rows.length === 1 && <p className="p-none">{t('filing.noMatch')}</p>}
        </div>
      )}
    </div>
  )
}
