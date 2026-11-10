/**
 * Shared star-map / terrain visual metrics (SAI-334 / Owner Q1–Q7).
 * Stock → circle size; depth → distance from Sai; activity → glow; edges → link weight.
 * Terrain (SAI-336) reuses the same stock/depth/activity and adds maturity for peak height.
 */

export const DEPTH_WEIGHTS = {
  cite: 0.4,
  confirm: 0.3,
  crossLink: 0.2,
  openDistrict: 0.1,
} as const

export type DepthKind = keyof typeof DEPTH_WEIGHTS

export type DepthEvent = { domainId: string; kind: DepthKind; at: string }

export type DomainMetricInput = {
  id: string
  /** Confirmed concept count for this domain. */
  confirmedConcepts: number
  /** Confirmed claims that currently have support evidence. */
  evidencedClaims: number
  /** Distinct sources backing the domain. */
  uniqueSources: number
}

export type DomainMetrics = {
  id: string
  stock: number
  depth: number
  activity: number
  /** Orbit ring index 0=near, 1=mid, 2=far */
  ring: 0 | 1 | 2
  orb: number
  radius: number
  glow: number
  /** Maturity 0–1, or null when sample is too small (資料不足). */
  maturity: number | null
  maturityInsufficient: boolean
}

export const ORBIT_RADII = [300, 430, 565] as const
export const ORBIT_CAPACITY = 8
/** Below this confirmed+candidate claim sample, maturity is shown as 資料不足. */
export const MATURITY_MIN_SAMPLE = 3

const STORE_KEY = 'sai.star.depth.v1'
const RETAIN_MS = 365 * 24 * 60 * 60 * 1000

export function knowledgeStock(d: DomainMetricInput): number {
  return Math.max(0, d.confirmedConcepts) + Math.max(0, d.evidencedClaims) + Math.max(0, d.uniqueSources)
}

export function loadDepthEvents(now = Date.now()): DepthEvent[] {
  try {
    const raw = JSON.parse(localStorage.getItem(STORE_KEY) || '[]')
    if (!Array.isArray(raw)) return []
    const cut = now - RETAIN_MS
    return raw.filter((e): e is DepthEvent =>
      e && typeof e.domainId === 'string' && e.kind in DEPTH_WEIGHTS && typeof e.at === 'string'
      && Date.parse(e.at) >= cut)
  } catch {
    return []
  }
}

export function saveDepthEvents(events: DepthEvent[]): void {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(events.slice(-4000)))
  } catch { /* private mode */ }
}

export function recordDepthEvent(domainId: string, kind: DepthKind, at = new Date().toISOString()): DepthEvent[] {
  const next = loadDepthEvents().concat([{ domainId, kind, at }])
  saveDepthEvents(next)
  return next
}

export function depthScore(domainId: string, events: DepthEvent[], now = Date.now()): number {
  const day = 24 * 60 * 60 * 1000
  let score = 0
  for (const e of events) {
    if (e.domainId !== domainId) continue
    const age = Math.max(0, now - Date.parse(e.at))
    // Soft half-life ~45 days so older depth still counts but recent weighs more.
    const decay = Math.pow(0.5, age / (45 * day))
    score += DEPTH_WEIGHTS[e.kind] * decay
  }
  return score
}

/** Recent activity for glow: events in the last 14 days, unweighted count scaled 0–1. */
export function activityScore(domainId: string, events: DepthEvent[], now = Date.now()): number {
  const cut = now - 14 * 24 * 60 * 60 * 1000
  let n = 0
  for (const e of events) {
    if (e.domainId === domainId && Date.parse(e.at) >= cut) n += 1
  }
  return Math.max(0, Math.min(1, n / 8))
}

/**
 * Maturity = confirmed-with-support / (confirmed + candidates).
 * Denominator 0 → insufficient. Sample below MATURITY_MIN_SAMPLE → insufficient (still returns ratio for display).
 */
export function knowledgeMaturity(confirmedWithEvidence: number, confirmed: number, candidates: number): {
  maturity: number | null
  insufficient: boolean
} {
  const den = confirmed + candidates
  if (den <= 0) return { maturity: null, insufficient: true }
  const ratio = Math.max(0, Math.min(1, confirmedWithEvidence / den))
  const insufficient = den < MATURITY_MIN_SAMPLE
  return { maturity: ratio, insufficient }
}

/**
 * Peak height for terrain. Small samples keep the ratio for the label but cap the drawn height
 * so one confirmed claim cannot look like a mature mountain (Owner Q6).
 */
export function terrainPeakHeight(confirmedWithEvidence: number, confirmed: number, candidates = 0): {
  peak: number
  maturity: number | null
  insufficient: boolean
} {
  const mat = knowledgeMaturity(confirmedWithEvidence, confirmed, candidates)
  if (mat.maturity == null) return { peak: 0.12, maturity: null, insufficient: true }
  if (mat.insufficient) return { peak: Math.max(0.12, mat.maturity * 0.35), maturity: mat.maturity, insufficient: true }
  return { peak: mat.maturity, maturity: mat.maturity, insufficient: false }
}

export function edgeStrength(sharedConceptCount: number): number {
  return Math.min(1.2 + sharedConceptCount * 0.5, 4)
}

function radiusFromStock(stock: number): number {
  return 16 + Math.sqrt(Math.max(1, stock)) * 1.9
}

/**
 * Assign orbit rings by depth rank (highest depth → nearest). Overflow spills to the next farther ring.
 */
export function assignOrbits(domains: { id: string; depth: number }[]): Map<string, { ring: 0 | 1 | 2; orb: number }> {
  // Highest relationship depth closest to Sai. Zero-depth domains start on the far ring and only
  // spill inward when farther rings are already full (unlikely). Overflow spills outward.
  const sorted = [...domains].sort((a, b) => b.depth - a.depth || a.id.localeCompare(b.id))
  const out = new Map<string, { ring: 0 | 1 | 2; orb: number }>()
  const filled = [0, 0, 0]
  for (const d of sorted) {
    let ring: 0 | 1 | 2 = d.depth > 0 ? 0 : 2
    if (d.depth > 0 && d.depth < 0.4) ring = 1
    while (filled[ring] >= ORBIT_CAPACITY && ring < 2) ring = (ring + 1) as 0 | 1 | 2
    // Zero-depth overflow from a full far ring: pull into mid so angles stay readable.
    if (d.depth <= 0 && filled[2] >= ORBIT_CAPACITY && filled[1] < ORBIT_CAPACITY) ring = 1
    if (d.depth <= 0 && filled[ring] >= ORBIT_CAPACITY && ring > 0 && filled[0] < ORBIT_CAPACITY) ring = 0
    filled[ring] += 1
    out.set(d.id, { ring, orb: ORBIT_RADII[ring] })
  }
  return out
}

export function computeDomainMetrics(
  domains: DomainMetricInput[],
  events: DepthEvent[],
  maturitySamples?: Record<string, { confirmedWithEvidence: number; confirmed: number; candidates: number }>,
  now = Date.now(),
): DomainMetrics[] {
  const withDepth = domains.map((d) => ({
    id: d.id,
    stock: knowledgeStock(d),
    depth: depthScore(d.id, events, now),
    activity: activityScore(d.id, events, now),
  }))
  const orbits = assignOrbits(withDepth)
  return withDepth.map((d) => {
    const o = orbits.get(d.id) || { ring: 2 as const, orb: ORBIT_RADII[2] }
    const sample = maturitySamples?.[d.id]
    const mat = sample
      ? knowledgeMaturity(sample.confirmedWithEvidence, sample.confirmed, sample.candidates)
      : { maturity: null, insufficient: true }
    return {
      id: d.id,
      stock: d.stock,
      depth: d.depth,
      activity: d.activity,
      ring: o.ring,
      orb: o.orb,
      radius: radiusFromStock(d.stock),
      glow: 0.25 + 0.75 * d.activity,
      maturity: mat.maturity,
      maturityInsufficient: mat.insufficient,
    }
  })
}
