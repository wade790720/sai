import { createContext, useContext, useMemo, useRef, useState, type ComponentProps, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Upload } from 'lucide-react'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import { pickedFromDrop, type CollectionImport } from '../../sai-home/collection/useCollectionImport'
import { importOutcomes, routeKey, type ImportOutcome } from './model'

const OK: ReadonlySet<ImportOutcome> = new Set(['added', 'duplicate', 'figure'])

const hasFiles = (e: DragEvent) => [...e.dataTransfer.types].includes('Files')

type Note = 'busy' | 'dropUnreadable' | null

interface ImportState {
  imp: CollectionImport
  pick: () => void
  dropNote: Note
  busy: boolean
}

const ImportCtx = createContext<ImportState | null>(null)

function useImport(): ImportState {
  const got = useContext(ImportCtx)
  if (!got) throw new Error('LibraryImport parts must sit inside <ImportZone>')
  return got
}

/**
 * 「匯入檔案」: originals go into the Library and nothing else. Each batch is one collection, uploaded and
 * inventoried; it is never released or confirmed, so no 提煉, no growth and no 整理 start from here.
 * `imp` lives in the Library store, which reloads the Library when a batch ends.
 * The zone is the element files can be dropped on; it owns the file input that <ImportButton> opens.
 */
export function ImportZone({ imp, children, ...rest }: Omit<ComponentProps<'div'>, 'className'> & { imp: CollectionImport }) {
  const { t } = useTranslation('saiShell')
  const input = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [dropNote, setDropNote] = useState<Note>(null)
  const busy = imp.phase === 'uploading' || imp.phase === 'inventory'
  const state = useMemo<ImportState>(() => ({ imp, pick: () => input.current?.click(), dropNote, busy }), [imp, dropNote, busy])
  return (
    <ImportCtx.Provider value={state}>
      <div {...rest} className={dragging ? 'ldrop' : undefined}
        onDragOver={(e) => { if (!hasFiles(e)) return; e.preventDefault(); setDragging(true) }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false) }}
        onDrop={(e) => {
          if (!hasFiles(e)) return
          e.preventDefault()
          setDragging(false)
          if (busy) { setDropNote('busy'); return }
          setDropNote(null)
          pickedFromDrop(e.dataTransfer).then(imp.start, () => setDropNote('dropUnreadable'))
        }}>
        <input ref={input} type="file" multiple hidden aria-label={t('library.import.pick')} data-testid="v85-lib-import-input"
          onChange={(e) => {
            const files = [...(e.target.files ?? [])].map((file) => ({ file, path: file.name }))
            e.target.value = ''
            setDropNote(null)
            imp.start(files)
          }} />
        {children}
      </div>
    </ImportCtx.Provider>
  )
}

/** The 「匯入檔案」 button. The home shows it in the toolbar, or in the empty state. */
export function ImportButton() {
  const { t } = useTranslation('saiShell')
  const { busy, pick } = useImport()
  return (
    <Button data-testid="v85-lib-import" busy={busy} onClick={pick}>
      <Upload size={14} aria-hidden="true" />{t('library.import.pick')}
    </Button>
  )
}

/** Progress while it runs, then one line per file. All of it is one polite live region, so a screen reader reads the rows once. */
export function ImportReport() {
  const { t } = useTranslation('saiShell')
  const { imp, dropNote, busy } = useImport()
  const finished = imp.phase === 'ready' || imp.phase === 'failed'
  const rows = finished ? importOutcomes(imp.collection?.items ?? [], imp.failedUploads) : []
  const batchError = imp.error && !(imp.error === 'collection_empty' && imp.failedUploads.length) ? imp.error : null
  const count = (o: string) => rows.filter((r) => r.outcome === o).length
  const added = count('added')
  const already = count('duplicate')
  const failed = rows.length - added - already - count('figure')
  return (
    <div className="limport" data-testid="v85-lib-import-report">
      <div role="status">
        {(busy || finished) && (
          <p className="lsum" data-testid="v85-lib-import-summary">
            {imp.phase === 'uploading' && t('library.import.uploading', { done: imp.done, total: imp.total })}
            {imp.phase === 'inventory' && t('library.import.reading')}
            {finished && (batchError
              ? t(batchError === 'network' ? 'library.import.outcome.offline' : 'library.import.batchFailed', { code: batchError })
              : t('library.import.summary', { added, already, failed }))}
          </p>
        )}
        {dropNote && (dropNote !== 'busy' || busy) && <p className="lerr" data-testid="v85-lib-import-drop-note">{t(`library.import.${dropNote}`)}</p>}
        {rows.length > 0 && (
          <ul data-testid="v85-lib-import-rows">
            {rows.map((r) => (
              <li key={r.path + r.outcome} data-outcome={r.outcome} className={OK.has(r.outcome) ? '' : 'lerr'}>
                <b>{r.path}</b> {t(`library.import.outcome.${r.outcome}`, { code: r.code })}
                {r.sourceId && <> <Link data-go={`src:${routeKey(r.sourceId)}`}>{t('library.import.open')}</Link></>}
              </li>
            ))}
          </ul>
        )}
      </div>
      {busy && <progress aria-label={t('library.import.progress')} value={imp.phase === 'inventory' ? undefined : imp.done} max={imp.total} />}
    </div>
  )
}
