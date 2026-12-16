/**
 * Collection intake (INTAKE-COLLECTION-001), pure, no React, no I/O.
 *
 *   pick / drop -> uploading (n of N) -> inventory
 *   -> confirm releases Knowledge, then confirms Personal
 *
 * The runtime decides what each file is. Personal files wait, and the card says why.
 */

import type { EgressRoute } from '../../home/attachments/model'

export type Route = 'knowledge' | 'personal'

export type CollectionItem = {
  path: string
  /** The path as uploaded, before a shared top folder was stripped. */
  original_path?: string
  /** Set when these bytes were already staged by an earlier import: the item is a hidden copy. */
  same_bytes_as?: string
  /** Set when this path was imported before with other bytes: the item is that original's new version. */
  revision_of?: string
  run_id?: string
  folder: string
  kind: string
  status: 'STAGED' | 'UNREADABLE' | 'FIGURE' | 'IMAGE' | 'UNSUPPORTED'
  reason?: string
  title?: string
  route?: Route | null
  route_proposed?: Route
  category?: string | null
  signals?: string[]
  activated?: boolean
  figure_of?: string[]
  /** Set once the Owner confirmed the file as Personal Context. */
  personal_context_id?: string
}

export type CollectionFolder = {
  name: string
  files: number
  readable: number
  knowledge: number
  activated: number
  unreadable: number
  figures: number
  topics: string[]
}

export type Collection = {
  id: string
  name: string
  status: 'OPEN' | 'INVENTORIED' | 'CONFIRMED'
  file_count: number
  items: CollectionItem[]
  summary: null | {
    files: number
    readable: number
    unreadable: Record<string, number>
    unsupported: Record<string, number>
    figures: number
    personal: string[]
    problems: { path: string; reason: string }[]
    activated: number
    folders: CollectionFolder[]
  }
  /** Where this collection's images could be sent to read their text, before anything is sent. Empty: nowhere. */
  vision_routes?: EgressRoute[]
}

/** One picked or dropped file and its path inside the collection. */
export type Picked = { file: File; path: string }

/** A folder pick gives webkitRelativePath; a drop gives the entry path; a plain pick only the name. */
export function pickedPath(file: File, entryPath?: string): string {
  const raw = entryPath || (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name
  return raw.replace(/\\/g, '/').replace(/^\/+/, '')
}

/** What the Owner can move between Knowledge and Personal Context: staged documents and unreferenced images. */
export function triageRows(c: Collection): CollectionItem[] {
  const rows = c.items.filter((i) => i.status === 'STAGED' || i.status === 'IMAGE')
  return [...rows.filter((i) => i.route_proposed === 'personal'), ...rows.filter((i) => i.route_proposed !== 'personal')]
}

/** Only the routes the Owner changed are sent; the runtime keeps its proposal for the rest. */
export function changedRoutes(c: Collection, picks: Record<string, Route>): Record<string, Route> {
  const out: Record<string, Route> = {}
  for (const i of triageRows(c)) {
    const want = picks[i.path]
    if (want && want !== i.route) out[i.path] = want
  }
  return out
}

/** Folders that still have Knowledge files to activate. */
export function pendingFolders(c: Collection): CollectionFolder[] {
  return (c.summary?.folders ?? []).filter((f) => f.knowledge > f.activated)
}

export type IntakeProgress = { staged: number; shelved: number; waiting: number; unreadable: number }

/** The four states of one drop: staged, on the shelf, waiting for the Owner, unreadable. */
export function intakeProgress(c: Collection): IntakeProgress {
  let staged = 0
  let shelved = 0
  let waiting = 0
  let unreadable = 0
  for (const item of c.items) {
    if (item.status === 'UNREADABLE') {
      unreadable += 1
      continue
    }
    if (item.status !== 'STAGED' && item.status !== 'IMAGE') continue
    if (item.route === 'personal') {
      if (c.status !== 'CONFIRMED') waiting += 1
      continue
    }
    if (item.activated) shelved += 1
    else if (item.status === 'STAGED') staged += 1
  }
  return { staged, shelved, waiting, unreadable }
}

export type Phase = 'idle' | 'uploading' | 'inventory' | 'ready' | 'confirming' | 'activating' | 'failed'

/** The orb shows work while the drop is busy (the home's existing reasoning state). */
export const busyPhase = (p: Phase) => p === 'uploading' || p === 'inventory' || p === 'confirming' || p === 'activating'
