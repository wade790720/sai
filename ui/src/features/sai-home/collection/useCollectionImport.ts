import { useCallback, useMemo, useRef, useState } from 'react'
import {
  RuntimeHttpError,
  runtimeActivateCollection,
  runtimeConfirmCollection,
  runtimeReleaseCollection,
  runtimeCollectionInventory,
  runtimeCreateCollection,
  runtimeReadCollectionImages,
  runtimeUploadCollectionFile,
} from '../../../lib/runtimeApi'
import type { EgressRoute } from '../../home/attachments/model'
import { pickedPath, type Collection, type Phase, type Picked, type Route } from './model'

const PARALLEL = 3

const codeOf = (err: unknown) => (err instanceof RuntimeHttpError ? err.code || `http_${err.status}` : 'network')

export type CollectionImport = {
  phase: Phase
  done: number
  total: number
  failedUploads: { path: string; code: string }[]
  activateFailures: { path: string; error: string }[]
  collection: Collection | null
  error: string | null
  /** `source: 'instagram'` marks one zip as an Instagram export; the runtime then reads its posts. */
  start: (files: Picked[], source?: 'instagram') => void
  /** Release Knowledge, then confirm Personal routes. */
  confirm: (routes: Record<string, Route>) => void
  activate: (folder?: string) => void
  /** Read the text of the batch's images through the routes the person ticked. */
  readImages: (consent: EgressRoute[]) => void
  close: () => void
}

/**
 * Upload one collection, inventory it; Knowledge shelves on confirm.
 * `looseIsNew`: a loose file in a batch is a new original even when an earlier file had its name.
 */
export function useCollectionImport({ looseIsNew = false }: { looseIsNew?: boolean } = {}): CollectionImport {
  const [phase, setPhase] = useState<Phase>('idle')
  const [done, setDone] = useState(0)
  const [total, setTotal] = useState(0)
  const [failedUploads, setFailed] = useState<{ path: string; code: string }[]>([])
  const [activateFailures, setActivateFailures] = useState<{ path: string; error: string }[]>([])
  const [collection, setCollection] = useState<Collection | null>(null)
  const [error, setError] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)

  const start = useCallback((files: Picked[], source?: 'instagram') => {
    if (!files.length) return
    abort.current?.abort()
    const ctl = new AbortController()
    abort.current = ctl
    setPhase('uploading'); setDone(0); setTotal(files.length); setFailed([]); setActivateFailures([]); setCollection(null); setError(null)
    const name = files[0].path.includes('/') ? files[0].path.split('/')[0] : ''
    void (async () => {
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
              setFailed((p) => [...p, { path: f.path, code: codeOf(err) }])
            }
            setDone((n) => n + 1)
          }
        }
        await Promise.all(Array.from({ length: PARALLEL }, worker))
        if (ctl.signal.aborted) return
        setPhase('inventory')
        const inventoried = await runtimeCollectionInventory(created.id)
        setCollection(inventoried)
        setPhase('ready')
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return
        setError(codeOf(err))
        setPhase('failed')
      }
    })()
  }, [looseIsNew])

  const run = useCallback((busy: Phase, fn: () => Promise<Collection>) => {
    setPhase(busy)
    setError(null)
    fn().then((c) => { setCollection(c); setPhase('ready') }).catch((err: unknown) => { setError(codeOf(err)); setPhase('ready') })
  }, [])

  const confirm = useCallback((routes: Record<string, Route>) => {
    if (!collection) return
    run('confirming', async () => {
      const released = await runtimeReleaseCollection(collection.id)
      setActivateFailures(released.failed ?? [])
      // INTAKE-ONEFLOW: Personal routes are confirmed only after Knowledge is on the shelf.
      return runtimeConfirmCollection(collection.id, routes)
    })
  }, [collection, run])
  const activate = useCallback((folder?: string) => {
    if (!collection) return
    run('activating', async () => (await runtimeActivateCollection(collection.id, folder)).collection)
  }, [collection, run])
  const readImages = useCallback((consent: EgressRoute[]) => {
    if (!collection) return
    run('inventory', () => runtimeReadCollectionImages(collection.id, consent))
  }, [collection, run])
  const close = useCallback(() => {
    abort.current?.abort()
    setPhase('idle'); setCollection(null); setError(null); setFailed([]); setActivateFailures([])
  }, [])

  return useMemo(() => ({ phase, done, total, failedUploads, activateFailures, collection, error, start, confirm, activate, readImages, close }),
    [phase, done, total, failedUploads, activateFailures, collection, error, start, confirm, activate, readImages, close])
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
