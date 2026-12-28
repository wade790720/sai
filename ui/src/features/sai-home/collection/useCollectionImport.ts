import { useCallback, useMemo, useRef, useState } from 'react'
import {
  RuntimeHttpError,
  runtimeActivateCollection,
  runtimeConfirmCollection,
  runtimeReleaseCollection,
  runtimeCollectionInventory,
  runtimeCreateCollection,
  runtimeDriveImport,
  runtimeReadCollectionImages,
  runtimeUploadCollectionFile,
  type CollectionRead,
  type DriveImportResult,
} from '../../../lib/runtimeApi'
import type { EgressRoute } from '../../home/attachments/model'
import { pickedPath, type Collection, type Phase, type Picked, type Route } from './model'

const PARALLEL = 3

/** `records`: the import records other programs held, on `collection_busy`. */
type FailedUpload = { path: string; code: string; records?: string[] }

/** One file picked in Google Drive: what the runtime did with it, or the code of the failure. */
export type DriveRow = { name: string; result?: DriveImportResult; code?: string }

export type CollectionImport = {
  phase: Phase
  done: number
  total: number
  failedUploads: FailedUpload[]
  activateFailures: { path: string; error: string }[]
  collection: Collection | null
  driveRows: DriveRow[]
  error: string | null
  /** The import records other programs hold (`collection_busy`), each once, when they stopped the whole import, or null. */
  busyFiles: string[] | null
  /** The files are stored, and some or all are not active. */
  inactive: boolean
  /** `source: 'instagram'` marks one zip as an Instagram export; the runtime then reads its posts. */
  start: (files: Picked[], source?: 'instagram') => void
  /** Import files picked in Google Drive, one after the other. */
  startDrive: (files: { id: string; name: string }[], consent: string | null) => void
  /** Release Knowledge, then confirm Personal routes. */
  confirm: (routes: Record<string, Route>) => void
  activate: (folder?: string) => void
  /** Read the text of the batch's images through the routes the person ticked. */
  readImages: (consent: EgressRoute[]) => void
  retryActivation: () => void
  close: () => void
}

const codeOf = (err: unknown) => err instanceof RuntimeHttpError ? err.code || `http_${err.status}` : 'network'
const heldRecords = (err: unknown) => err instanceof RuntimeHttpError && err.code === 'collection_busy' ? err.files : undefined
const eachOnce = (errs: unknown[]) => [...new Set(errs.flatMap((err) => heldRecords(err) ?? []))]

/**
 * Upload one collection, inventory it; Knowledge shelves on confirm.
 * `looseIsNew`: a loose file in a batch is a new original even when an earlier file had its name.
 */
export function useCollectionImport({ looseIsNew = false }: { looseIsNew?: boolean } = {}): CollectionImport {
  const [phase, setPhase] = useState<Phase>('idle')
  const [done, setDone] = useState(0)
  const [total, setTotal] = useState(0)
  const [failedUploads, setFailed] = useState<FailedUpload[]>([])
  const [activateFailures, setActivateFailures] = useState<{ path: string; error: string }[]>([])
  const [collection, setCollection] = useState<Collection | null>(null)
  const [driveRows, setDriveRows] = useState<DriveRow[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busyFiles, setBusyFiles] = useState<string[] | null>(null)
  const [inactive, setInactive] = useState(false)
  const abort = useRef<AbortController | null>(null)

  const stop = useCallback((err: unknown, refused: unknown[] = []) => {
    setError(codeOf(err))
    if (heldRecords(err)) setBusyFiles(eachOnce([...refused, err]))
  }, [])
  const take = useCallback((read: CollectionRead) => { setCollection(read.collection); setInactive(Boolean(read.activation_error)) }, [])

  const begin = useCallback((count: number) => {
    abort.current?.abort()
    const ctl = new AbortController()
    abort.current = ctl
    setPhase('uploading'); setDone(0); setTotal(count); setFailed([]); setActivateFailures([]); setCollection(null); setDriveRows([]); setError(null); setBusyFiles(null); setInactive(false)
    return ctl
  }, [])

  const start = useCallback((files: Picked[], source?: 'instagram') => {
    if (!files.length) return
    const ctl = begin(files.length)
    const name = files[0].path.includes('/') ? files[0].path.split('/')[0] : ''
    void (async () => {
      const refused: unknown[] = []
      try {
        const created = await runtimeCreateCollection(name, looseIsNew)
        let next = 0
        const worker = async () => {
          while (next < files.length && !ctl.signal.aborted) {
            const f = files[next++]
            try {
              await runtimeUploadCollectionFile(created.id, f.path, f.file, ctl.signal, source)
            } catch (err) {
              if ((err as Error)?.name === 'AbortError') return
              refused.push(err)
              setFailed((p) => [...p, { path: f.path, code: codeOf(err), records: heldRecords(err) }])
            }
            setDone((n) => n + 1)
          }
        }
        await Promise.all(Array.from({ length: PARALLEL }, worker))
        if (ctl.signal.aborted) return
        // Nothing is stored, so a held record stopped the whole import and not one file of it.
        if (refused.length === files.length && refused.some(heldRecords)) setBusyFiles(eachOnce(refused))
        setPhase('inventory')
        take(await runtimeCollectionInventory(created.id))
        setPhase('ready')
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return
        stop(err, refused)
        setPhase('failed')
      }
    })()
  }, [looseIsNew, begin, stop, take])

  const startDrive = useCallback((files: { id: string; name: string }[], consent: string | null) => {
    if (!files.length) return
    const ctl = begin(files.length)
    void (async () => {
      for (const { id, name } of files) {
        const row: DriveRow = await runtimeDriveImport(id, consent).then((result) => ({ name, result }), (err: unknown) => ({ name, code: codeOf(err) }))
        if (ctl.signal.aborted) return
        setDriveRows((rows) => [...rows, row])
        setDone((n) => n + 1)
      }
      setPhase('ready')
    })()
  }, [begin])

  const run = useCallback((busy: Phase, fn: () => Promise<CollectionRead>) => {
    setPhase(busy)
    setError(null); setBusyFiles(null)
    fn().then((read) => { take(read); setPhase('ready') }).catch((err: unknown) => { stop(err); setPhase('ready') })
  }, [stop, take])

  const confirm = useCallback((routes: Record<string, Route>) => {
    if (!collection) return
    run('confirming', async () => {
      const released = await runtimeReleaseCollection(collection.id)
      setActivateFailures(released.failed ?? [])
      // INTAKE-ONEFLOW: Personal routes are confirmed only after Knowledge is on the shelf.
      return { collection: await runtimeConfirmCollection(collection.id, routes) }
    })
  }, [collection, run])
  const activate = useCallback((folder?: string) => {
    if (!collection) return
    run('activating', () => runtimeActivateCollection(collection.id, folder))
  }, [collection, run])
  const readImages = useCallback((consent: EgressRoute[]) => {
    if (!collection) return
    run('inventory', () => runtimeReadCollectionImages(collection.id, consent))
  }, [collection, run])
  const retryActivation = useCallback(() => {
    if (!collection) return
    run('inventory', () => runtimeCollectionInventory(collection.id))
  }, [collection, run])
  const close = useCallback(() => {
    abort.current?.abort()
    setPhase('idle'); setCollection(null); setDriveRows([]); setError(null); setBusyFiles(null); setInactive(false); setFailed([]); setActivateFailures([])
  }, [])

  return useMemo(() => ({ phase, done, total, failedUploads, activateFailures, collection, driveRows, error, busyFiles, inactive, start, startDrive, confirm, activate, readImages, retryActivation, close }),
    [phase, done, total, failedUploads, activateFailures, collection, driveRows, error, busyFiles, inactive, start, startDrive, confirm, activate, readImages, retryActivation, close])
}

/** Every file of a drop, folders walked (DataTransfer entries), each with its path inside the drop. */
export async function pickedFromDrop(dt: DataTransfer): Promise<Picked[]> {
  const entries = [...dt.items].map((i) => i.webkitGetAsEntry?.()).filter((e): e is FileSystemEntry => Boolean(e))
  if (!entries.length) return [...dt.files].map((file) => ({ file, path: pickedPath(file) }))
  const out: Picked[] = []
  const walk = async (entry: FileSystemEntry): Promise<void> => {
    if (entry.isFile) {
      const file = await new Promise<File>((ok, fail) => (entry as FileSystemFileEntry).file(ok, fail))
      out.push({ file, path: pickedPath(file, entry.fullPath) })
      return
    }
    const reader = (entry as FileSystemDirectoryEntry).createReader()
    // readEntries answers in batches until it returns an empty one.
    for (;;) {
      const batch = await new Promise<FileSystemEntry[]>((ok, fail) => reader.readEntries(ok, fail))
      if (!batch.length) break
      for (const child of batch) await walk(child)
    }
  }
  for (const e of entries) await walk(e)
  return out
}
