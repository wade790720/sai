/**
 * Collection intake (INTAKE-COLLECTION-001), pure, no React, no I/O.
 *
 *   pick / drop -> uploading (n of N) -> inventory
 *   -> confirm releases every staged document, a file triaged as Personal too (ADR-134 point 10)
 *
 * The runtime decides what each file is.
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
  /** Set when the Owner had moved these bytes to Personal before: the file is not activated and not on the shelf. */
  kept_personal?: boolean
  /** The person deleted its source since. */
  deleted?: boolean
  /** Set while the person has this file turned off: importing it again leaves it off. */
  off?: boolean
  /** The version in use of another file, when `off` and this file has the content of an older version of it. */
  newest?: string | null
  /** Set with `off` on a new version that is out only because another file with its content is off. */
  same_as_off?: boolean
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

export type Picked = { file: File; path: string }

/** A folder pick gives webkitRelativePath; a drop gives the entry path; a plain pick only the name. */
export function pickedPath(file: File, entryPath?: string): string {
  const raw = entryPath || (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name
  return raw.replace(/\\/g, '/').replace(/^\/+/, '')
}

export type Phase = 'idle' | 'uploading' | 'inventory' | 'ready' | 'confirming' | 'activating' | 'failed'
