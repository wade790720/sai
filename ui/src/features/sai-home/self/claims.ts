import {
  RuntimeHttpError, runtimePersonalContextClaims, runtimeSelfDocument,
  type PersonalContextClaim, type SelfDocItem, type SelfDocument,
} from '../../../lib/runtimeApi'

/**
 * The minimal layered self and goal model: each layer is a set of Personal Context categories, and every
 * statement in it is a claim read through the claim contract (scope personal_context:<category>).
 * Nothing here is stored; the layers are a reading of the categories.
 */
export const LAYERS = [
  { layer: 'self', categories: ['VALUE', 'PREFERENCE', 'INTEREST'] },
  { layer: 'goal', categories: ['GOAL'] },
  { layer: 'other', categories: ['PROFILE', 'CONSTRAINT', 'LANGUAGE'] },
] as const
export type Layer = (typeof LAYERS)[number]['layer']
export const SELF_CATEGORIES: readonly string[] = LAYERS.flatMap((l) => l.categories)

/** 這陣子的你 (30 days, the change list's window), 今年的你 (this calendar year), 以前的你. */
export type Period = 'recent' | 'year' | 'earlier'
export const PERIODS: Period[] = ['recent', 'year', 'earlier']
const RECENT_DAYS = 30

export type Statement = { claim: PersonalContextClaim; item: SelfDocItem | null; category: string; period: Period }
export type SelfModel = { doc: SelfDocument; statements: Statement[] }

/** When the statement last became what it is: the item's creation or its confirmation, whichever is later. */
export function touchedAt(claim: PersonalContextClaim, item: SelfDocItem | null): string {
  const created = item?.created_at
  if (!created) return claim.at
  const confirmed = item.metadata?.confirmed_at
  return typeof confirmed === 'string' && confirmed > created ? confirmed : created
}

/** The time layer of a moment, in the person's own time zone. */
export function periodOf(iso: string, now: Date): Period {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return 'earlier'
  if (now.getTime() - d.getTime() <= RECENT_DAYS * 86400_000) return 'recent'
  return d.getFullYear() === now.getFullYear() ? 'year' : 'earlier'
}

/** The document (narratives, evidence, change list) and each category's claims, joined by claim id. */
export async function loadSelfModel(status?: string, now = new Date()): Promise<SelfModel> {
  const [doc, ...lists] = await Promise.all([
    runtimeSelfDocument(),
    ...SELF_CATEGORIES.map((c) => runtimePersonalContextClaims(c, status)),
  ])
  const items = new Map(doc.sections.flatMap((s) => [...s.confirmed, ...s.candidates]).filter((i) => i.claim).map((i) => [i.claim!.id, i]))
  const statements = lists.flatMap((list, n) => list.map((claim) => {
    const item = items.get(claim.id) ?? null
    return { claim, item, category: SELF_CATEGORIES[n], period: periodOf(touchedAt(claim, item), now) }
  }))
  return { doc, statements }
}

/** One node on the star map's 你 side. Rejected and put-away claims are never one. */
export type YouClaim = { id: string; text: string; status: 'candidate' | 'confirmed'; layer: Layer; at: string }

/** The claims alone, without the document: the star map never shows narratives or evidence. */
export async function loadYouClaims(): Promise<YouClaim[]> {
  const settled = await Promise.allSettled(SELF_CATEGORIES.map((c) => runtimePersonalContextClaims(c)))
  // One slow or broken category must not blank the map; only a total failure counts as "could not be read".
  const failed = settled.find((r): r is PromiseRejectedResult => r.status === 'rejected')
  if (failed && settled.every((r) => r.status === 'rejected')) throw failed.reason
  const layerOf = (category: string) => LAYERS.find((l) => (l.categories as readonly string[]).includes(category))!.layer
  return settled.flatMap((r, n) => r.status === 'rejected' ? [] : r.value.flatMap(({ id, text, status, at }) =>
    status === 'candidate' || status === 'confirmed' ? [{ id, text, status, layer: layerOf(SELF_CATEGORIES[n]), at }] : []))
}

/** The saiSelf line that explains a failed claim action. */
export function claimErrorKey(e: unknown): string {
  const code = e instanceof RuntimeHttpError ? e.code : null
  switch (code) {
    case 'stale_version': case 'bad_transition': case 'not_found': return 'claim.error.stale'
    case 'duplicate_of': return 'claim.error.duplicate'
    case 'text_empty': case 'text_too_long': return 'claim.error.text'
    case 'not_supported_for_personal_context': return 'claim.error.notSupported'
    default: return 'review.failed'
  }
}
