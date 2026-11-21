import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import { Input } from '../../../components/Input'
import { runtimeCreateConcept } from '../../../lib/runtimeApi'
import { useHighlights } from './HighlightStore'
import { pickerRows, type ConceptOption, type PickRow } from './model'

/**
 * File under (KNOWLEDGE-FILE-PICKER): a searchable picker instead of a long
 * <select>. Unfiled first, then Sai's suggestion, then every domain as a
 * heading with its concepts under it and a "+ New concept" row that makes a
 * candidate concept in that domain. Typing searches every concept. Concepts
 * the person has not confirmed say "Inferred" (推測).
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
  const { concepts, domains, reloadConcepts } = useHighlights()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  /** The "+ New concept" row that is taking a name, and that name. */
  const [naming, setNaming] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const wrap = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const id = useId()
  const rows = useMemo(() => pickerRows({ concepts, domains, suggestion: suggestion ?? null, query }), [concepts, domains, suggestion, query])
  // Consecutive rows that share a heading: Unfiled and Sai's suggestion, then each domain (concepts and its "+ New concept").
  const sections: { head: string; rows: PickRow[] }[] = []
  for (const row of rows) {
    const head = row.kind === 'match' || row.kind === 'new' ? row.group ?? t('filing.noDomain') : ''
    const last = sections[sections.length - 1]
    if (last && last.head === head) last.rows.push(row)
    else sections.push({ head, rows: [row] })
  }
  const known = value ? concepts.find((c) => c.id === value) ?? (suggestion?.id === value ? suggestion : null) ?? current : null

  const close = (refocus: boolean) => {
    setOpen(false)
    setQuery('')
    setActive(0)
    setNaming(null)
    setError(false)
    if (refocus) trigger.current?.focus()
  }
  const pick = (row: PickRow) => {
    if (row.kind === 'new') { setNaming(row.key); setName(query.trim()); setError(false); return }
    onChange(row.id)
    close(true)
  }
  const create = async (row: PickRow) => {
    const label = name.trim()
    if (!label || busy) return
    setBusy(true)
    try {
      const { candidate } = await runtimeCreateConcept(label, row.domainId)
      await reloadConcepts()
      onChange(candidate.id)
      close(true)
    } catch {
      setError(true)
    }
    setBusy(false)
  }
  const labelOf = (row: PickRow) => (row.kind === 'unfiled' ? t('filing.unfiledLater') : row.kind === 'new' ? t('filing.new') : row.label)
  const guess = (c: { confirmed: boolean } | null | undefined) => c && !c.confirmed && <span className="p-guess">{t('filing.guess')}</span>

  return (
    <div
      ref={wrap}
      className="sn-hl-pick"
      onBlur={(e) => { if (open && !wrap.current?.contains(e.relatedTarget as Node)) close(false) }}
    >
      <Button ref={trigger} className="p-trigger" disabled={disabled} aria-haspopup="listbox" aria-expanded={open} onClick={() => (open ? close(false) : setOpen(true))}>
        <span className="p-value">{known ? known.label : value ? t('filing.unknown') : t('filing.unfiledLater')}</span>
        {value && value === suggestion?.id && <span className="p-sai">{t('filing.saiTag')}</span>}
        {guess(known)}
        <span className="p-caret" aria-hidden>▾</span>
      </Button>
      {open && (
        <div className="p-panel">
          <Input
            autoFocus
            className="p-search"
            role="combobox"
            aria-expanded
            aria-controls={`${id}-list`}
            aria-autocomplete="list"
            aria-activedescendant={rows[active] ? `${id}-${active}` : undefined}
            aria-label={t('filing.search')}
            placeholder={t('filing.search')}
            value={query}
            onChange={(e) => { setQuery(e.target.value); setActive(0); setNaming(null) }}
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
                      className={`p-opt${i === active ? ' on' : ''}${row.id === value && row.kind !== 'new' ? ' sel' : ''}${row.kind === 'new' ? ' new' : ''}`}
                      onMouseDown={(e) => { if (naming !== row.key) e.preventDefault() }}
                      onMouseEnter={() => setActive(i)}
                      onClick={() => { if (naming !== row.key) pick(row) }}
                    >
                      {naming === row.key ? (
                        <Input
                          autoFocus
                          className="p-name"
                          maxLength={120}
                          value={name}
                          disabled={busy}
                          placeholder={t('filing.newPlaceholder')}
                          aria-label={t('filing.newPlaceholder')}
                          onChange={(e) => setName(e.target.value)}
                          onKeyDown={(e) => {
                            e.stopPropagation()
                            if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); void create(row) }
                            else if (e.key === 'Escape') { e.preventDefault(); setNaming(null) }
                          }}
                        />
                      ) : (
                        <span className="p-label">{labelOf(row)}</span>
                      )}
                      {row.kind === 'sai' && <span className="p-sai">{t('filing.saiTag')}</span>}
                      {row.kind === 'match' && guess(row)}
                    </div>
                  )
                })}
              </div>
            ))}
          </div>
          {error && <p className="p-err">{t('filing.createFailed')}</p>}
          {query && !rows.some((r) => r.kind === 'match') && <p className="p-none">{t('filing.noMatch')}</p>}
        </div>
      )}
    </div>
  )
}
