/*
 * RUNTIME-CHAT-003D: client checks are advisory; the runtime is authoritative. Uploaded is
 * not read: reading happens in the chat turn, and what came of it is the runtime's
 * attachment_reads receipt, never a client guess.
 */

export type Family = 'text' | 'pdf' | 'image'

export const MB = 1024 * 1024
export const LIMITS = {
  perMessage: 4,
  totalBytes: 40 * MB,
  bytes: { text: 2 * MB, pdf: 20 * MB, image: 10 * MB } as Record<Family, number>,
}

export const ACCEPT = '.txt,.md,.markdown,.pdf,.png,.jpg,.jpeg,.webp,text/plain,text/markdown,application/pdf,image/png,image/jpeg,image/webp'

const BY_EXT: Record<string, Family> = { txt: 'text', md: 'text', markdown: 'text', pdf: 'pdf', png: 'image', jpg: 'image', jpeg: 'image', webp: 'image' }
const BY_MIME: Record<string, Family> = {
  'text/plain': 'text', 'text/markdown': 'text', 'application/pdf': 'pdf',
  'image/png': 'image', 'image/jpeg': 'image', 'image/webp': 'image',
}

export type EgressRoute = { provider: string; model: string; egress_host: string | null }
export type AnswerRoute = EgressRoute & { external?: boolean }

/** The runtime's 201 / GET receipt (003A–003D). Never bytes, never a path. */
export type AttachmentReceipt = {
  attachment_id: string
  display_name: string
  kind: string
  mime: string
  size: number
  state: string
  width?: number
  height?: number
  extraction?: { status: string; failure_code?: string | null }
  vision_egress?: EgressRoute | null
  vision_fallbacks?: EgressRoute[]
  answer_route?: AnswerRoute | null
}

export type ChipStatus = 'uploading' | 'uploaded' | 'failed' | 'rejected' | 'removing'

export type Chip = {
  key: string
  name: string
  size: number
  family: Family | null
  status: ChipStatus
  /** A stable code; the UI turns it into words (zh-TW / en). */
  error?: string
  retryable?: boolean
  receipt?: AttachmentReceipt
}

/** A person's file name, never a path; control characters dropped. */
export function displayName(raw: string): string {
  const last = (raw || '').replace(/\\/g, '/').split('/').pop() || ''
  const clean = [...last].filter((c) => c > '\u001f' && c !== '\u007f').join('').trim().replace(/^\.+|\.+$/g, '')
  return clean.slice(0, 120) || 'attachment'
}

/** X-Sai-Filename: percent-encoded UTF-8 of the display name. */
export function filenameHeader(raw: string): string {
  return encodeURIComponent(displayName(raw))
}

export function familyOf(name: string, mime: string): Family | null {
  const ext = displayName(name).split('.').pop()?.toLowerCase() || ''
  if (ext in BY_EXT) return BY_EXT[ext]
  return BY_MIME[(mime || '').toLowerCase()] ?? null
}

let counter = 0
export const newKey = () => `chip-${Date.now().toString(36)}-${(counter += 1)}`

/** Which of `files` may start uploading next to `existing`, in order, so the
 *  fifth file (or the one that tips the total over 40 MB) is the one refused. */
export function admit(existing: Chip[], files: { name: string; size: number; type: string }[]): Chip[] {
  const live = existing.filter((c) => c.status !== 'rejected')
  let count = live.length
  let total = live.reduce((sum, c) => sum + c.size, 0)
  return files.map((f) => {
    const base = { key: newKey(), name: displayName(f.name), size: f.size, family: familyOf(f.name, f.type) }
    const reject = (error: string): Chip => ({ ...base, status: 'rejected', error, retryable: false })
    if (!base.family) return reject('type_unsupported')
    if (f.size <= 0) return reject('empty')
    if (f.size > LIMITS.bytes[base.family]) return reject(`too_large_${base.family}`)
    if (count >= LIMITS.perMessage) return reject('too_many')
    if (total + f.size > LIMITS.totalBytes) return reject('total_too_large')
    count += 1
    total += f.size
    return { ...base, status: 'uploading' }
  })
}

export type Action =
  | { type: 'added'; chips: Chip[] }
  | { type: 'uploaded'; key: string; receipt: AttachmentReceipt }
  | { type: 'failed'; key: string; error: string; retryable: boolean }
  | { type: 'retry'; key: string }
  | { type: 'removing'; key: string }
  | { type: 'removed'; key: string }
  | { type: 'restored'; chip: Chip }
  | { type: 'sent' }

export function reduce(chips: Chip[], a: Action): Chip[] {
  switch (a.type) {
    case 'added':
      return [...chips, ...a.chips]
    case 'uploaded':
      return chips.map((c) => (c.key === a.key && c.status === 'uploading' ? { ...c, status: 'uploaded', receipt: a.receipt, error: undefined } : c))
    case 'failed':
      return chips.map((c) => (c.key === a.key ? { ...c, status: 'failed', error: a.error, retryable: a.retryable } : c))
    case 'retry':
      return chips.map((c) => (c.key === a.key && c.status === 'failed' && c.retryable ? { ...c, status: 'uploading', error: undefined } : c))
    case 'removing':
      return chips.map((c) => (c.key === a.key ? { ...c, status: 'removing' } : c))
    case 'removed':
      return chips.filter((c) => c.key !== a.key)
    case 'restored':
      return chips.some((c) => c.receipt?.attachment_id === a.chip.receipt?.attachment_id) ? chips : [...chips, a.chip]
    case 'sent':
      return chips.filter((c) => c.status !== 'uploaded')
  }
}

/** What a send would carry, and whether it must wait. */
export function sendState(chips: Chip[]): { ids: string[]; busy: boolean } {
  return {
    ids: chips.filter((c) => c.status === 'uploaded' && c.receipt).map((c) => c.receipt!.attachment_id),
    busy: chips.some((c) => c.status === 'uploading' || c.status === 'removing'),
  }
}

/** "" as a model means the provider's own default (the GPT subscription), so it is left out. */
export const routeName = (r: { provider?: string | null; model?: string | null }) => [r.provider, r.model].filter(Boolean).join(' · ')

export const routeKey = (r: EgressRoute) => `${r.provider}|${r.model}|${r.egress_host ?? ''}`

export const approvedRoutes = (routes: EgressRoute[], keys: Set<string>) => routes.filter((r) => keys.has(routeKey(r)))

/** True when an unapproved route replaces one the person approved earlier for the same provider
 *  (its model or host changed). An unticked fallback beside its approved primary is not a change. */
export function routeChanged(routes: EgressRoute[], keys: Set<string>): boolean {
  const current = new Set(routes.map(routeKey))
  const stale = [...keys].filter((k) => !current.has(k))
  return routes.some((r) => !keys.has(routeKey(r)) && stale.some((k) => k.startsWith(`${r.provider}|`)))
}

/** Every route an uploaded image in the composer could be sent to (first route
 *  and any declared fallback), de-duplicated, in order. */
export function imageRoutes(chips: Chip[]): EgressRoute[] {
  const seen = new Map<string, EgressRoute>()
  for (const c of chips) {
    if (c.status !== 'uploaded' || c.family !== 'image' || !c.receipt) continue
    for (const r of [c.receipt.vision_egress, ...(c.receipt.vision_fallbacks ?? [])]) {
      if (r && !seen.has(routeKey(r))) seen.set(routeKey(r), r)
    }
  }
  return [...seen.values()]
}

/** True when an uploaded image has no vision route at all (it will stay unread). */
export function imagesWithoutRoute(chips: Chip[]): number {
  return chips.filter((c) => c.status === 'uploaded' && c.family === 'image' && c.receipt && !c.receipt.vision_egress).length
}

/** A failed send is DEFINITE when the runtime answered with a 4xx (nothing was
 *  recorded); AMBIGUOUS when there was no answer or a 5xx. The turn may or may
 *  not be persisted, so it must be reconciled, never blindly resent. */
export function classifySendFailure(err: unknown): 'definite' | 'ambiguous' {
  const status = (err as { status?: number } | null)?.status
  return typeof status === 'number' && status >= 400 && status < 500 ? 'definite' : 'ambiguous'
}

/** Upload failures worth retrying: no answer, busy (429) or a server error. */
export function uploadRetryable(err: unknown): boolean {
  const status = (err as { status?: number } | null)?.status
  return typeof status !== 'number' || status === 429 || status >= 500
}

/** RUNTIME-DURABILITY-001: one unfinished send and the id that names it. */
export type PendingSend = {
  key: string
  text: string
  threadId: string | null
  attachmentIds: string[]
  consent: EgressRoute[] | undefined
  /** LIVING-004B: this send armed the one-shot Research switch. A retry keeps it. */
  research?: boolean
  /** LIVING-004C: the per-run web-search grant chosen for this send, if any. */
  search?: { granted: true; provider: string; egress_host: string; max_searches: number } | null
  /** The source the library asked this send to carry. Cleared once the send is saved. */
  selectedContext?: { type: string; id: string; label: string; summary?: string } | null
}

/** The same send again keeps its id; anything the person changed is a new send. */
export function pendingSend(
  prev: PendingSend | null,
  next: Omit<PendingSend, 'key'>,
): PendingSend {
  const same =
    prev !== null &&
    prev.text === next.text &&
    prev.threadId === next.threadId &&
    [...prev.attachmentIds].sort().join() === [...next.attachmentIds].sort().join() &&
    JSON.stringify(prev.consent ?? null) === JSON.stringify(next.consent ?? null) &&
    Boolean(prev.research) === Boolean(next.research) &&
    JSON.stringify(prev.search ?? null) === JSON.stringify(next.search ?? null) &&
    JSON.stringify(prev.selectedContext ?? null) === JSON.stringify(next.selectedContext ?? null)
  return { ...next, key: same ? prev.key : crypto.randomUUID() }
}
