import { useRef, useState, type DragEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Upload } from 'lucide-react'
import { Button } from '../../../components/Button'
import { Link } from '../../../components/Link'
import { pickedFromDrop, type CollectionImport } from '../../sai-home/collection/useCollectionImport'
import { importOutcomes, routeKey, type ImportOutcome } from './model'

const OK: ReadonlySet<ImportOutcome> = new Set(['added', 'duplicate', 'figure'])

const hasFiles = (e: DragEvent) => [...e.dataTransfer.types].includes('Files')

export interface LibraryImport {
  /** The 「匯入檔案」 button. The home shows it in the toolbar, or in the empty state. */
  button: ReactNode
  /** Progress while it runs, then one line per file. All of it is one polite live region, so a screen reader reads the rows once. */
  report: ReactNode
  /** Spread on the element files can be dropped on. */
  dropProps: {
    onDragOver: (e: DragEvent) => void
    onDragLeave: (e: DragEvent) => void
    onDrop: (e: DragEvent) => void
  }
  dragging: boolean
}

/**
 * 「匯入檔案」: originals go into the Library and nothing else. Each batch is one collection, uploaded and
 * inventoried; it is never released or confirmed, so no 提煉, no growth and no 整理 start from here.
 * `imp` lives in the Library store, which reloads the Library when a batch ends.
 */
export function useLibraryImport(imp: CollectionImport): LibraryImport {
  const { t } = useTranslation('saiShell')
  const input = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  // A drop that did not start a batch: one runs already, or the browser could not read the drop.
  const [dropNote, setDropNote] = useState<'busy' | 'dropUnreadable' | null>(null)
  const busy = imp.phase === 'uploading' || imp.phase === 'inventory'
  const finished = imp.phase === 'ready' || imp.phase === 'failed'

  const rows = finished ? importOutcomes(imp.collection?.items ?? [], imp.failedUploads) : []
  // Every upload failed: the inventory has nothing to read, and the rows already say why.
  const batchError = imp.error && !(imp.error === 'collection_empty' && imp.failedUploads.length) ? imp.error : null
  const count = (o: string) => rows.filter((r) => r.outcome === o).length
  const added = count('added')
  const already = count('duplicate')
  const failed = rows.length - added - already - count('figure')

  const button = (
    <Button data-testid="v85-lib-import" busy={busy} onClick={() => input.current?.click()}>
      <Upload size={14} aria-hidden="true" />{t('library.import.pick')}
    </Button>
  )
  const report = (
    <div className="limport" data-testid="v85-lib-import-report">
      <input ref={input} type="file" multiple hidden aria-label={t('library.import.pick')} data-testid="v85-lib-import-input"
        onChange={(e) => {
          const files = [...(e.target.files ?? [])].map((file) => ({ file, path: file.name }))
          e.target.value = ''
          setDropNote(null)
          imp.start(files)
        }} />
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
                {/* The source page has 刪除, for cleaning up an original imported by mistake. */}
                {r.sourceId && <> <Link data-go={`src:${routeKey(r.sourceId)}`}>{t('library.import.open')}</Link></>}
              </li>
            ))}
          </ul>
        )}
      </div>
      {busy && <progress aria-label={t('library.import.progress')} value={imp.phase === 'inventory' ? undefined : imp.done} max={imp.total} />}
    </div>
  )
  return {
    button,
    report,
    dragging,
    dropProps: {
      onDragOver: (e) => { if (!hasFiles(e)) return; e.preventDefault(); setDragging(true) },
      onDragLeave: (e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false) },
      onDrop: (e) => {
        if (!hasFiles(e)) return
        e.preventDefault()
        setDragging(false)
        if (busy) { setDropNote('busy'); return }
        setDropNote(null)
        pickedFromDrop(e.dataTransfer).then(imp.start, () => setDropNote('dropUnreadable'))
      },
    },
  }
}
