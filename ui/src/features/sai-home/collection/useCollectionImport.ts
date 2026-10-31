import { useCallback, useRef, useState } from 'react'
import {
  RuntimeHttpError,
  runtimeActivateCollection,
  runtimeConfirmCollection,
  runtimeReleaseCollection,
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
  /** True after an Activate that ran without a grant: growth was skipped, and the screen says so. */
  growthSkipped: boolean
  error: string | null
  start: (files: Picked[]) => void
  confirm: (routes: Record<string, Route>) => void
  /** `grantId`: an Owner grant for growing from these sources (LIB-ACTIVATE-GROWTH-GRANT-001). None: activate, grow nothing. */
  activate: (folder?: string, grantId?: string) => void
  close: () => void
}

/** Upload one collection, then release: Knowledge is shelved, Personal waits on the card. */
export function useCollectionImport(): CollectionImport {
  const [phase, setPhase] = useState<Phase>('idle')
  const [done, setDone] = useState(0)
  const [total, setTotal] = useState(0)
  const [failedUploads, setFailed] = useState<{ path: string; code: string }[]>([])
  const [activateFailures, setActivateFailures] = useState<{ path: string; error: string }[]>([])
  const [collection, setCollection] = useState<Collection | null>(null)
  const [growthSkipped, setGrowthSkipped] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)

  const start = useCallback((files: Picked[]) => {
    if (!files.length) return
    abort.current?.abort()
    const ctl = new AbortController()
    abort.current = ctl
    setPhase('uploading'); setDone(0); setTotal(files.length); setFailed([]); setActivateFailures([]); setCollection(null); setError(null); setGrowthSkipped(false)
    const name = files[0].path.includes('/') ? files[0].path.split('/')[0] : ''
    void (async () => {
      try {
        const created = await runtimeCreateCollection(name)
        let next = 0
        const worker = async () => {
          while (next < files.length && !ctl.signal.aborted) {
            const f = files[next++]
            try {
              await runtimeUploadCollectionFile(created.id, f.path, f.file, ctl.signal)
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
        const released = await runtimeReleaseCollection(created.id)
        setActivateFailures(released.failed ?? [])
        setCollection(released.collection)
        setPhase('ready')
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return
        setError(codeOf(err))
        setPhase('failed')
      }
    })()
  }, [])

  const run = useCallback((busy: Phase, fn: () => Promise<Collection>) => {
    setPhase(busy)
    setError(null)
    fn().then((c) => { setCollection(c); setPhase('ready') }).catch((err: unknown) => { setError(codeOf(err)); setPhase('ready') })
  }, [])

  const confirm = useCallback((routes: Record<string, Route>) => {
    if (collection) run('confirming', () => runtimeConfirmCollection(collection.id, routes))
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
