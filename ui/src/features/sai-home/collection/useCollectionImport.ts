import { useCallback, useRef, useState } from 'react'
import {
  RuntimeHttpError,
  runtimeActivateCollection,
  runtimeConfirmCollection,
  runtimeReleaseCollection,
  runtimeCollectionInventory,
  runtimeCreateCollection,
  runtimeUploadCollectionFile,
} from '../../../lib/runtimeApi'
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
  /** True after a release/activate that ran without a grant: growth was skipped, and the screen says so. */
  growthSkipped: boolean
  error: string | null
  /** `source: 'instagram'` marks one zip as an Instagram export; the runtime then reads its posts. */
  start: (files: Picked[], source?: 'instagram') => void
  /**
   * INTAKE-GROWTH-CONSENT-001: release Knowledge (optional grant), then confirm Personal routes.
   * `grantId` set → grow under that grant; omit → shelf with grant_missing / no model call.
   */
  confirm: (routes: Record<string, Route>, grantId?: string) => void
  /** `grantId`: an Owner grant for growing from these sources (LIB-ACTIVATE-GROWTH-GRANT-001). None: activate, grow nothing. */
  activate: (folder?: string, grantId?: string) => void
  close: () => void
}

/**
 * Upload one collection, inventory it; Knowledge shelves on confirm (with optional growth grant).
 * `looseIsNew`: a loose file in a batch is a new original even when an earlier file had its name.
 */
export function useCollectionImport({ looseIsNew = false }: { looseIsNew?: boolean } = {}): CollectionImport {
  const [phase, setPhase] = useState<Phase>('idle')
  const [done, setDone] = useState(0)
  const [total, setTotal] = useState(0)
  const [failedUploads, setFailed] = useState<{ path: string; code: string }[]>([])
  const [activateFailures, setActivateFailures] = useState<{ path: string; error: string }[]>([])
  const [collection, setCollection] = useState<Collection | null>(null)
  const [growthSkipped, setGrowthSkipped] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)

  const start = useCallback((files: Picked[], source?: 'instagram') => {
    if (!files.length) return
    abort.current?.abort()
    const ctl = new AbortController()
    abort.current = ctl
    setPhase('uploading'); setDone(0); setTotal(files.length); setFailed([]); setActivateFailures([]); setCollection(null); setError(null); setGrowthSkipped(false)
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
        // Inventory only: release waits for 「確認分流」 so growth consent can travel with it.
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

  const confirm = useCallback((routes: Record<string, Route>, grantId?: string) => {
    if (!collection) return
    run('confirming', async () => {
      const released = await runtimeReleaseCollection(collection.id, grantId)
      setActivateFailures(released.failed ?? [])
      // Only when Knowledge was shelved without a grant (growth rows exist and none ran under consent).
      setGrowthSkipped(!grantId && (released.growth?.length ?? 0) > 0)
      // Personal split after Knowledge is on the shelf (same order as INTAKE-ONEFLOW release-then-confirm).
      return runtimeConfirmCollection(collection.id, routes)
    })
  }, [collection, run])
  const activate = useCallback((folder?: string, grantId?: string) => {
    if (!collection) return
    setGrowthSkipped(!grantId)
    run('activating', async () => (await runtimeActivateCollection(collection.id, folder, grantId)).collection)
  }, [collection, run])
  const close = useCallback(() => {
    abort.current?.abort()
    setPhase('idle'); setCollection(null); setError(null); setFailed([]); setActivateFailures([]); setGrowthSkipped(false)
  }, [])

  return { phase, done, total, failedUploads, activateFailures, collection, growthSkipped, error, start, confirm, activate, close }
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
