import { fetchJson, getRuntimeApiBase, httpError } from './http'

/** One-way folder copy of originals, plus the zip of the same shape. */
export interface ArchiveStatus {
  enabled: boolean
  path: string
  default_path: string
  path_is_default: boolean
  /** The ledger was damaged and its folder could not be read: the person must choose a folder again. */
  needs_path?: boolean
  last_error: string
  /** File names whose import record or stored original is damaged: no wait repairs them, importing the file does. */
  import_again?: string[]
  /** Files the person changed at the path Sai uses now. */
  modified: string[]
  /** Files the person changed that stay at an old path after their source moved or was withdrawn. */
  kept?: string[]
  blocked: string[]
}

/** Rows of "your data" the runtime could not read at its last load, by store; a store with 0 is left out.
 * `kept`: where a whole file that did not load keeps a copy of its original bytes. */
export async function runtimeDataSkips(): Promise<{ skipped: Record<string, number>; kept: Record<string, string> }> {
  const body = await fetchJson<{ skipped?: Record<string, number>; kept?: Record<string, string> }>('/v1/settings/data-skips')
  return { skipped: body.skipped ?? {}, kept: body.kept ?? {} }
}

/** Whether the next start of Sai deletes all data, and what stopped the last start from doing it. */
export const runtimeEraseStatus = () => fetchJson<{ pending: boolean; problem: string }>('/v1/data/erase')

export const runtimeRequestErase = () => fetchJson('/v1/data/erase', { method: 'POST', body: JSON.stringify({ confirm: 'ERASE_ALL' }) })

export const runtimeCancelErase = () => fetchJson('/v1/data/erase', { method: 'DELETE' })

export async function runtimeArchive(): Promise<ArchiveStatus> {
  return fetchJson<ArchiveStatus>('/v1/library/archive')
}

export async function runtimeSetArchive(change: { enabled?: boolean; path?: string }): Promise<ArchiveStatus> {
  return fetchJson<ArchiveStatus>('/v1/library/archive', { method: 'POST', body: JSON.stringify(change) })
}

/** The originals a ZIP lacks: `records` are the import records Sai cannot read, `originals` counts the stored files it
 * cannot read. `files` names the first few of `count`. A `count` of 0: the ZIP lacks some, and only its list says which. */
export interface ArchiveMissing { count: number; files: string[]; records: string[]; originals: number }

function parseMissing(header: string | null): ArchiveMissing | null {
  if (!header) return null
  try {
    return JSON.parse(decodeURIComponent(header)) as ArchiveMissing
  } catch {
    return { count: 0, files: [], records: [], originals: 0 }
  }
}

export async function runtimeArchiveZip(): Promise<{ blob: Blob; missing: ArchiveMissing | null }> {
  const res = await fetch(`${getRuntimeApiBase()}/v1/library/archive.zip`)
  if (!res.ok) throw await httpError(res)
  return { blob: await res.blob(), missing: parseMissing(res.headers.get('X-Sai-Missing')) }
}
