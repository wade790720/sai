import i18n from '../../../i18n'
import {
  RuntimeHttpError, runtimePersonalContextClaims, runtimeSelfDocument,
  type PersonalContextClaim, type SelfDocItem, type SelfDocument,
} from '../../../lib/runtimeApi'
import { styleYouDisplay } from './model'

export const LAYERS = [
  { layer: 'self', categories: ['VALUE', 'PREFERENCE', 'INTEREST'] },
  { layer: 'goal', categories: ['GOAL', 'PROJECT'] },
  { layer: 'other', categories: ['PROFILE', 'CONSTRAINT', 'LANGUAGE'] },
] as const
export type Layer = (typeof LAYERS)[number]['layer']
export const SELF_CATEGORIES: readonly string[] = LAYERS.flatMap((l) => l.categories)

export type Period = 'recent' | 'year' | 'earlier'
export const PERIODS: Period[] = ['recent', 'year', 'earlier']
const RECENT_DAYS = 30

export type Statement = { claim: PersonalContextClaim; item: SelfDocItem | null; category: string; period: Period }
export type SelfModel = { doc: SelfDocument; statements: Statement[] }

export function touchedAt(claim: PersonalContextClaim, item: SelfDocItem | null): string {
  const created = item?.created_at
  if (!created) return claim.at
  const confirmed = item.metadata?.confirmed_at
  return typeof confirmed === 'string' && confirmed > created ? confirmed : created
}

export function periodOf(iso: string, now: Date): Period {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return 'earlier'
  if (now.getTime() - d.getTime() <= RECENT_DAYS * 86400_000) return 'recent'
  return d.getFullYear() === now.getFullYear() ? 'year' : 'earlier'
}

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

export type YouClaim = { id: string; text: string; tip?: string; status: 'candidate' | 'confirmed'; layer: Layer; at: string }

export async function loadYouClaims(): Promise<YouClaim[]> {
  const settled = await Promise.allSettled([
    ...SELF_CATEGORIES.map((c) => runtimePersonalContextClaims(c)),
    runtimeSelfDocument(),
  ])
  const claimSettled = settled.slice(0, SELF_CATEGORIES.length) as PromiseSettledResult<PersonalContextClaim[]>[]
  const failed = claimSettled.find((r): r is PromiseRejectedResult => r.status === 'rejected')
  if (failed && claimSettled.every((r) => r.status === 'rejected')) throw failed.reason
  const doc = settled[SELF_CATEGORIES.length]
  const items = new Map(
    doc.status === 'fulfilled'
      ? (doc.value as SelfDocument).sections.flatMap((s) => [...s.confirmed, ...s.candidates]).filter((i) => i.claim).map((i) => [i.claim!.id, i])
      : [],
  )
  const t = i18n.getFixedT(null, 'saiSelf')
  const layerOf = (category: string) => LAYERS.find((l) => (l.categories as readonly string[]).includes(category))!.layer
  return claimSettled.flatMap((r, n) => r.status === 'rejected' ? [] : r.value.flatMap(({ id, text, status, at }) => {
    if (status !== 'candidate' && status !== 'confirmed') return []
    const item = items.get(id)
    const display = item ? styleYouDisplay(item, t) : null
    return [{ id, text: display?.text ?? text, ...(display ? { tip: display.tip } : {}), status, layer: layerOf(SELF_CATEGORIES[n]), at }]
  }))
}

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
