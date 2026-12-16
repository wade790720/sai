import { createContext, useContext, useMemo, useRef, useState, type ComponentProps, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Upload } from 'lucide-react'
import { Button } from '../../../components/Button'
import { Checkbox } from '../../../components/Checkbox'
import { Link } from '../../../components/Link'
import { routeKey as egressKey, routeName, type EgressRoute } from '../../home/attachments/model'
import { pickedFromDrop, type CollectionImport } from '../../sai-home/collection/useCollectionImport'
import { importOutcomes, routeKey, type ImportOutcome } from './model'

const OK: ReadonlySet<ImportOutcome> = new Set(['added', 'revised', 'duplicate', 'figure', 'personal'])
/** Files the 讀取圖片文字 panel can still read: not read yet, or a reading that failed. */
const UNREAD: ReadonlySet<ImportOutcome> = new Set(['image', 'scanned', 'read_failed'])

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

const routeText = (r: EgressRoute) => `${routeName(r)}${r.egress_host ? `（${r.egress_host}）` : ''}`

/**
 * The batch's unread images go only to the routes ticked here, the first one first (ADR-049). Nothing is ticked at
 * first. The ticks belong to the batch and outlive the reading, so a failed reading is retried with one click.
 */
function ImageConsent({ routes, images, ticked, setTicked, onRead }: {
  routes: EgressRoute[]; images: number; ticked: ReadonlySet<string>
  setTicked: (update: (prev: ReadonlySet<string>) => ReadonlySet<string>) => void; onRead: (consent: EgressRoute[]) => void
}) {
  const { t } = useTranslation('saiShell')
  const approved = routes.filter((r) => ticked.has(egressKey(r)))
  return (
    <div className="limages" role="group" aria-label={t('library.import.images.title')} data-testid="v85-lib-import-images">
      <p>{t('library.import.images.lead', { count: images })}</p>
      {routes.map((r) => (
        <label key={egressKey(r)}>
          <Checkbox checked={ticked.has(egressKey(r))} onChange={(on) => setTicked((prev) => {
            const next = new Set(prev)
            if (on) next.add(egressKey(r))
            else next.delete(egressKey(r))
            return next
          })} />
          <span>{t('library.import.images.route', { route: routeText(r) })}</span>
        </label>
      ))}
      <Button data-testid="v85-lib-import-read-images" disabled={!approved.length} onClick={() => onRead(approved)}>
        {t('library.import.images.read')}
      </Button>
    </div>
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
  const revised = count('revised')
  const already = count('duplicate')
  const failed = rows.length - added - revised - already - count('figure')
  const routes = imp.collection?.vision_routes ?? []
  const unread = rows.filter((r) => UNREAD.has(r.outcome)).length
  const waiting = (o: ImportOutcome) => UNREAD.has(o) && routes.length > 0
  const batch = imp.collection?.id ?? ''
  const [consent, setConsent] = useState<{ batch: string; ticked: ReadonlySet<string> }>({ batch: '', ticked: new Set() })
  const ticked = consent.batch === batch ? consent.ticked : new Set<string>()
  return (
    <div className="limport" data-testid="v85-lib-import-report">
      <div role="status">
        {(busy || finished) && (
          <p className="lsum" data-testid="v85-lib-import-summary">
            {imp.phase === 'uploading' && t('library.import.uploading', { done: imp.done, total: imp.total })}
            {imp.phase === 'inventory' && t('library.import.reading')}
            {finished && (batchError
              ? t(batchError === 'network' ? 'library.import.outcome.offline' : 'library.import.batchFailed', { code: batchError })
              : t(revised ? 'library.import.summaryRevised' : 'library.import.summary', { added, revised, already, failed }))}
          </p>
        )}
        {dropNote && (dropNote !== 'busy' || busy) && <p className="lerr" data-testid="v85-lib-import-drop-note">{t(`library.import.${dropNote}`)}</p>}
        {rows.length > 0 && (
          <ul data-testid="v85-lib-import-rows">
            {rows.map((r) => (
              <li key={r.path + r.outcome} data-outcome={r.outcome} className={OK.has(r.outcome) || waiting(r.outcome) ? '' : 'lerr'}>
                <b>{r.path}</b> {t(`library.import.outcome.${waiting(r.outcome) ? `${r.outcome}Unread` : r.outcome}`, { code: r.code })}
                {r.sourceId && <> <Link data-go={`src:${routeKey(r.sourceId)}`}>{t('library.import.open')}</Link></>}
              </li>
            ))}
          </ul>
        )}
      </div>
      {finished && routes.length > 0 && unread > 0 && (
        <ImageConsent routes={routes} images={unread} ticked={ticked} onRead={imp.readImages}
          setTicked={(update) => setConsent({ batch, ticked: update(ticked) })} />
      )}
      {busy && <progress aria-label={t('library.import.progress')} value={imp.phase === 'inventory' ? undefined : imp.done} max={imp.total} />}
    </div>
  )
}
