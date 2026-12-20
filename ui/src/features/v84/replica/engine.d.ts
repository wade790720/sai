import type { ChangeRow, WeeklyReview, WorldDistrict } from '../../../lib/runtimeApi'
import type { YouClaim } from '../../sai-home/self/claims'
import type { MapLink } from './conceptLinks'
import type { TimelineItem } from '../timeline'
import type { OrbState } from '../orbState'

export interface ReplicaConcept {
  label: string
  description: string
  confirmed: boolean
  /** `go` opens that source's library page (`src:<key>`) when the source is in the library. */
  sources: { label: string; go?: string }[]
  /** The Library regions its sources sit in (`go` is `shelf:<key>`); null while the Library is still loading. */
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
  /** Breadcrumb steps after 「檔案庫」, the last one current. */
  crumbs(route: LibraryRoute): { label: string; route: string }[]
  /** True when the Library has loaded and no longer has the region, source or refined document of this page. */
  gone?(route: LibraryRoute): boolean
  /** For − and +: the region page key a source or refined document sits in, a region page's first source key, a source's refined document id, a refined document's source key. Null while unknown. */
  around(route: LibraryRoute): { shelf: string | null; first: string | null; refined: string | null; source?: string | null; /** False until the Library has loaded. */ ready: boolean }
  /** ⌘ K rows: `go` is a route such as `src:<key>`. */
  palette(): { go: string; label: string; meta: string }[]
  /** Sources that are not activated yet. */
  staged(): number
  /** Reorganise suggestions waiting in 「需要你」. While any wait, 未歸屬 does not offer 整理檔案庫 again. */
  proposals(): number
  /** The Library's 「整理檔案庫」 label. */
  reorgLabel(): string
}

/** What the prototype engine reads from the runtime. */
export type AskSubject = { route: string; label: string }

export interface ReplicaAdapter {
  /** Development build: 週回顧 always shows, and `?weekly=locked` or `?weekly=new` simulates the two states. A production build passes false. */
  dev: boolean
  text(key: string, vars?: Record<string, unknown>): string
  dateline: string
  greeting: string
  /** Escaped HTML for the real sections of today's letter. */
  todayHTML: string
  /** Today's letter as escaped HTML: the summary chips and the body. Read on every draw, so a late answer shows. */
  letter(): { props: string; html: string }
  /** Regions, then 未歸屬. `count` is concepts; `sources` and `toRefine` are the Library's counts (null or omitted: not read). */
  domains: { id: string; label: string; count: number; sources?: number | null; toRefine?: number | null; /** The Library page key (`shelf:<key>`). */ libraryKey?: string; unplaced?: boolean; /** Governed stock inputs. Null or omitted means that feed did not answer. Zero is a real empty count. */ confirmedConcepts?: number | null; evidencedClaims?: number | null; confirmedClaims?: number | null; candidateClaims?: number | null; uniqueSources?: number | null; /** Confirmed claims on this domain with ENTAILED support and review disputed. */ disputedClaims?: number | null; /** Workspace claims with no topic ids. The same number on every domain. */ unplacedClaims?: number | null; /** Workspace claims, each id once (SAI-383). The same number on every row. */ totalClaims?: number | null; /** Nodes: a concept (kind omitted or 'concept') opens its page, a refined document opens in the Library. */ concepts: ({ kind?: 'concept'; id: string; label: string; n: number; alsoIn?: string[]; /** This copy is in the concept's home region. */ home?: boolean } | { kind: 'refined'; id: string; label: string; stale: boolean })[]; /** Concepts past the drawn ones: no node, listed in the region's side panel. */ more?: { kind?: 'concept'; id: string; label: string; n: number; alsoIn?: string[]; home?: boolean }[] }[]
  /** Relations between concepts on the map, cross-region first. Optional: a map with none draws no links. */
  conceptLinks?: (Omit<MapLink, 'sources'> & { sources: { label: string; go?: string }[] })[]
  /** Rejects one relation candidate through the candidate review path. A rejected promise keeps the link. */
  rejectLink?(id: string): Promise<void>
  confirmLink?(id: string, revision: number): Promise<void>
  rejectRegion?(id: string): Promise<void>
  decideLearned?(item: { id: string; kind: string; revision: number }, action: 'confirm' | 'reject'): Promise<void>
  /** The weekly review's placements: 移出 detaches a placement Sai made; one accept opens a suggested region for its whole group. */
  placements?: { moveOut(placementId: string): Promise<void>; acceptGroup(name: string): Promise<void> }
  /** Domain pairs that share a concept (a domain id is a `domains[].id`). */
  links: { a: string; b: string; count: number; since: string; concepts: { id: string; label: string }[] }[]
  /** Questions answered with no citation, grouped; `near` is a domain id or empty. */
  unknowns: { id: string; question: string; asked: number; near: string }[]
  /** The district panel's stored facts per domain id. Null when they could not be read. */
  districts: Record<string, WorldDistrict> | null
  concept(id: string): ReplicaConcept | undefined
  /** The concept page drew its action area (`el`) for concept `id`; null for both when the page shows no concept. React draws the actions into it. */
  mountConcept?(el: HTMLElement | null, id: string | null): void
  /** Opens the conversation page on this thread. */
  openChat(id: string): void
  /** Opens concept `id` where the star map shows it (`concept:<id>` links). */
  openConcept?(id: string): void
  /** Empties the conversation page for a new conversation. Saves nothing. */
  newChat(): void
  /** Starts a new conversation with `text`. `subject` is the object of the page it was typed on, as the 關於 chip names it:
   *  `src:<key>`, `shelf:<key>` or `concept:<id>`. Null on a page-level page. */
  send(text: string, subject?: AskSubject | null): void
  search(): void
  /** Opens the first-run flow again (the real tour). */
  startTour(): void
  /** Called on every redraw with the page showing: a doc kind (`chats`, `settings`, …) or a map level. */
  onView(page: string): void
  /** True while the map was drawn from older data than the workspace has (it waited while a React screen showed). */
  stale?(): boolean
  /** Draws the map again from the current data; the engine has written the page to open into the URL. */
  restart?(): void
  onTheme(theme: 'light' | 'dark'): void
  /** The weekly review (週回顧). `load` never calls a model; `write` asks for the summary and rejects when the model fails. */
  weekly: {
    load(week?: string): Promise<WeeklyReview>
    write(week: string): Promise<WeeklyReview>
  }
  library: ReplicaLibrary
  /** The sidebar line 「我們一起走了…」 and its tooltip. null while the Workspace has no record or the read failed: the line stays hidden. */
  together: { label: string; title: string } | null
  /** Names and routes for change rows (weekly review). The sidebar timeline UI is gone. */
  timeline: {
    resolve(rows: readonly ChangeRow[]): TimelineItem[]
  }
  /** 「關於你」: the engine routes to it; React draws it into the element it is given. */
  self: { mount(el: HTMLElement): void }
  /** The star map's 你 side: candidate and confirmed Personal Context claims. null when they could not be read. */
  you: YouClaim[] | null
}

/** 最近造訪 and the ← → history, handed from one engine to the next when the map is drawn again. */
export type ReplicaTrail = { readonly eng: string }

export interface ReplicaHandle {
  go(route: string): Promise<void>
  /** Resolves once a page change in progress has finished (at most about 2 s), so a restart then reads the new page from the URL. */
  idle(): Promise<void>
  /** Draws one orb state on all three orbs and the line under the sidebar orb; with `go`, a route such as `doc:reorg`, the line is a link to that screen. A repeat of the current state changes nothing, so a screen reader hears each change once. */
  setOrb(state: OrbState, text: string, go?: string | null): void
  relabelDomain(domainId: string, label: string): void
  /** A library screen finished drawing: redraw the breadcrumb and the margin notes. */
  libraryDrawn(): void
  relabel(): void
  /** The library's sources or suggestions changed: redraw the star map's 新進來源 and the side panel. */
  redrawTimeline(): void
  destroy(): ReplicaTrail
}

/** The saved theme ('sai-theme'), else the system preference. */
export function storedTheme(): string
export function startReplica(root: HTMLElement, adapter: ReplicaAdapter, trail?: ReplicaTrail): ReplicaHandle

/** Character diff of two texts as escaped HTML with `<del>` and `<ins>`. */
export function diff(a: string, b: string): string
