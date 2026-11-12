import type { ChangeRow, DistrictAutomation, WeeklyReview, WorldDistrict } from '../../../lib/runtimeApi'
import type { YouClaim } from '../../sai-home/self/claims'
import type { TimelineItem } from '../timeline'

export type ReplicaPanel = 'chat' | 'settings' | 'knowledge' | 'review'

export interface ReplicaConcept {
  label: string
  description: string
  confirmed: boolean
  /** `go` opens that source's library page (`src:<key>`) when the source is in the library. */
  sources: { label: string; go?: string }[]
  /** The library topic pages its sources sit on (`go` is `shelf:<key>`); null while the library is still loading. */
  shelves: { label: string; go: string }[] | null
}

export type LibraryView = 'lib' | 'shelf' | 'src' | 'intake' | 'reorg' | 'refined'

/** Where the library is. `shelf` and `source` are URL-safe keys (see features/v84/library/model.ts). */
export interface LibraryRoute {
  view: LibraryView
  shelf: string | null
  source: string | null
  /** A domain key to scroll to on the library home (from the star map). */
  domain: string | null
  /** Refined document id when view is `refined`. */
  refined?: string | null
}

/** The v8.5 library. The engine routes; React draws each screen into the element it is given. */
export interface ReplicaLibrary {
  mount(el: HTMLElement, route: LibraryRoute): void
  /** Breadcrumb steps after 「圖書館」, the last one current. */
  crumbs(route: LibraryRoute): { label: string; route: string }[]
  /** The Library region with this star-map region id, when it holds sources. `key` scrolls the Library home to it. */
  domainShelf(regionId: string): { key: string; count: number } | null
  /** ⌘K rows: `go` is a route such as `src:<key>`. */
  palette(): { go: string; label: string; meta: string }[]
  /** Sources that are not activated yet. */
  staged(): number
}

/** What the prototype engine reads from the runtime. Everything not listed here is the prototype's MOCK data. */
export interface ReplicaAdapter {
  /** Developer switch. Real data shows either way; true adds the demo of each unfinished part in a dashed box, false shows one line for it. */
  mock: boolean
  /** Development build: 週回顧 always shows, and `?weekly=locked` or `?weekly=new` simulates the two states. A production build passes false. */
  dev: boolean
  text(key: string, vars?: Record<string, unknown>): string
  dateline: string
  greeting: string
  /** Escaped HTML for the real sections of today's letter. */
  todayHTML: string
  /** Today's letter as escaped HTML: the summary chips and the body. Read on every draw, so a late answer shows. */
  letter(): { props: string; html: string }
  /** Largest first. `unit: 'sources'` is a shelf skeleton (份來源). Omitted means distilled concepts. */
  domains: { id: string; label: string; /** Library domain string when `label` is a display name. The library link uses it. */ shelfLabel?: string; count: number; unit?: 'sources' | 'concepts'; /** Governed stock inputs. Null or omitted means that feed did not answer. Zero is a real empty count. */ confirmedConcepts?: number | null; evidencedClaims?: number | null; confirmedClaims?: number | null; candidateClaims?: number | null; uniqueSources?: number | null; /** Confirmed claims on this domain with ENTAILED support and review disputed. */ disputedClaims?: number | null; /** Workspace claims with no topic ids. The same number on every domain. */ unplacedClaims?: number | null; /** Workspace claims, each id once (SAI-383). The same number on every row. */ totalClaims?: number | null; concepts: { id: string; label: string; n: number; /** `concept` opens the concept page and ignores `shelf`. Missing kind keeps the shelf-presence route. */ kind?: 'topic' | 'concept'; /** Library shelf key. A topic opens that source list. */ shelf?: string; refinedDone?: number; refinedTotal?: number }[] }[]
  /** Domain pairs that share a concept (a domain id is a `domains[].id`). */
  links: { a: string; b: string; count: number; since: string; concepts: { id: string; label: string }[] }[]
  /** One stored snapshot per day, oldest first. null when the history could not be read. */
  history: { date: string; domains: { id: string; source_count: number; concept_count: number }[]; links: { a: string; b: string; count: number }[] }[] | null
  /** Questions answered with no citation, grouped; `near` is a domain id or empty. */
  unknowns: { id: string; question: string; asked: number; near: string }[]
  /** The district panel's stored facts per domain id. Null when they could not be read. */
  districts: Record<string, WorldDistrict> | null
  /** Saves the person's automation level for a domain. A rejected promise puts the old level back. */
  setAutomation(domainId: string, level: DistrictAutomation): Promise<void>
  concept(id: string): ReplicaConcept | undefined
  threads(): { id: string; title: string; when: string }[]
  openChat(id: string): void
  send(text: string): void
  search(): void
  /** Opens the first-run flow again (the real tour). */
  startTour(): void
  openPanel(kind: Exclude<ReplicaPanel, 'chat'>): void
  onView(): void
  onTheme(theme: 'light' | 'dark'): void
  /** The weekly review (週回顧). `load` never calls a model; `write` asks for the summary and rejects when the model fails. */
  weekly: {
    load(week?: string): Promise<WeeklyReview>
    write(week: string): Promise<WeeklyReview>
  }
  library: ReplicaLibrary
  /** The sidebar line 「我們一起走了…」 and its tooltip. null while the Workspace has no record or the read failed: the line stays hidden. */
  together: { label: string; title: string } | null
  /** The sidebar timeline. `recent` is the last 30 local days and `older` everything before them, both oldest first; a rejected promise shows the failure state. */
  timeline: {
    load(part: 'recent' | 'older'): Promise<ChangeRow[]>
    /** Names and routes for the rows, read at draw time so a late library still names its sources. */
    resolve(rows: readonly ChangeRow[]): TimelineItem[]
    text(key: string, vars?: Record<string, unknown>): string
    lang(): string
  }
  /** 「關於你」: the engine routes to it; React draws it into the element it is given. */
  self: { mount(el: HTMLElement): void }
  /** The star map's 你 side: candidate and confirmed Personal Context claims. null when they could not be read. */
  you: YouClaim[] | null
}

export interface ReplicaHandle {
  go(route: string): Promise<void>
  relabelDomain(domainId: string, label: string): void
  /** A library screen finished drawing: redraw the breadcrumb and the margin notes. */
  libraryDrawn(): void
  relabel(): void
  /** The library's sources changed: draw the timeline again so its rows pick up their names, and the star map's 待歸架 with the new count. */
  redrawTimeline(): void
  destroy(): void
}

export function startReplica(root: HTMLElement, adapter: ReplicaAdapter): ReplicaHandle

/** Character diff of two texts as escaped HTML with `<del>` and `<ins>`. */
export function diff(a: string, b: string): string
