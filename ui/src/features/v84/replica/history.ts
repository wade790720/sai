import { leavePage } from '../library/kept.ts'
import type { Routes, Snapshot } from './routes.ts'

/** One visited page; `at` is its position in the browser history, counted from the first page. */
export interface Entry { s: Snapshot; at: number }
/** 最近造訪 and the ← → history as one engine hands them to the next, with stored region ids. `at` is the page showing. */
export interface SavedTrail { eng: string; at: number; nativeHistory: boolean; items: Entry[]; recent: Snapshot[] }
/** What the engine writes on a browser history entry. `eng` and `at` name the entry for as long as the tab keeps it, also across page loads. */
interface EntryState { saiV84?: boolean; eng: string; at: number }

const STORED = 'sai.trail', VERSION = 1
type StoredTrail = Pick<SavedTrail, 'eng' | 'items' | 'recent'>
const KINDS: unknown[] = ['city', 'district', 'topic', 'doc'] satisfies Snapshot['kind'][]
const isPage = (s: Snapshot | null | undefined) => KINDS.includes(s?.kind) && Object.values(s!).every((v) => v === null || typeof v === 'string')
/** Takes the stored trail out of this tab's storage: it is outdated from the next step on. Null when there is none this version can read. */
function takeStored(): StoredTrail | null {
  try {
    const raw = sessionStorage.getItem(STORED)
    sessionStorage.removeItem(STORED)
    const { version, eng, items, recent } = JSON.parse(raw ?? '{}')
    return version === VERSION && items.every((x: Entry | null) => Number.isInteger(x?.at) && isPage(x?.s)) && recent.every(isPage) ? { eng, items, recent } : null
  } catch { return null /* sessionStorage can throw when blocked, and a value of another shape throws here. */ }
}
/** The trail of the entry showing after a page load. Without a stored one for it, the trail is that entry alone. */
function loadTrail(): SavedTrail | undefined {
  const stored = takeStored(), here = history.state as EntryState | null
  if (!here?.saiV84) return undefined
  const { items, recent } = stored?.eng === here.eng ? stored : { items: [], recent: [] }
  return { eng: here.eng, at: here.at, nativeHistory: true, items, recent }
}

export const samePage = (a: Snapshot, b: Snapshot): boolean => JSON.stringify(a) === JSON.stringify(b)
const page = (s: Snapshot): Snapshot => (s.kind === 'doc' && s.ls ? { ...s, ls: s.ls.split('?')[0] } : s)
/** 最近造訪 lists pages: two passages of one source are one. */
const onePage = (a: Snapshot, b: Snapshot): boolean => samePage(page(a), page(b))
const byPlace = (a: Entry, b: Entry) => a.at - b.at
const uniq = (list: Snapshot[]) => list.filter((x, i) => list.findIndex((y) => onePage(y, x)) === i)

export type Trail = ReturnType<typeof createTrail>

/** The pages visited in this tab, mirrored into the browser history. It goes on from `handed`, or after a page load from the entry showing. */
export function createTrail({ url, known, portable }: Pick<Routes, 'url' | 'known' | 'portable'>, handed?: SavedTrail) {
  const saved = handed ?? loadTrail()
  let eng = saved?.eng ?? Math.random().toString(36).slice(2)
  let items: Entry[] = [], index = -1, recent: Snapshot[] = [], native = false
  const state = () => ({ saiV84: true, eng, at: items[index].at })
  const replaceUrl = (s: Snapshot) => {
    try { history.replaceState(state(), '', url(s)) } catch { /* a sandboxed frame has no history to write */ }
  }
  /** Drops the pages ahead that the browser no longer holds. An address opened over this page drops them while no engine runs to see it, and neither the navigation type nor history.length tells. A browser without the Navigation API keeps none; each comes back when the person goes to it. */
  const dropGone = () => {
    const { at } = items[index]
    let here = -1, held: NavigationHistoryEntry[] = []
    try {
      const nav = window.navigation as Navigation | undefined
      here = nav?.currentEntry?.index ?? -1
      if (here >= 0) held = nav!.entries()
    } catch { /* a browser may refuse to show its history; no page ahead is kept then */ }
    items = items.filter((x) => x.at <= at || held[here + x.at - at]?.url === new URL(url(x.s), location.href).href)
  }
  /** `s` becomes the page after the current one; the pages ahead of it are dropped. */
  const append = (s: Snapshot) => {
    const old = items[index]
    items = [...items.slice(0, index + 1), { s, at: old.at + 1 }]
    index++
    recent = uniq([old.s, ...recent]).slice(0, 8)
  }
  const save = (): SavedTrail => ({ eng, at: items[index].at, nativeHistory: native, items: items.map((x) => ({ ...x, s: portable(x.s) })), recent: recent.map(portable) })

  return {
    /** Starts at `initial`, among the saved pages that still exist. */
    start(initial: Snapshot) {
      const cur: Entry = { s: initial, at: saved?.at ?? 0 }
      items = [cur]
      for (const x of saved?.items ?? []) { const s = x.at !== cur.at && known(x.s); if (s) items.push({ s, at: x.at }) }
      items.sort(byPlace)
      index = items.indexOf(cur)
      if (saved) {
        recent = saved.recent.flatMap((s) => known(s) ?? [])
        native = saved.nativeHistory
      }
      if (!handed) dropGone()
    },
    /** The browser shows this page again from its back-forward cache, without a page load. */
    shownAgain() {
      takeStored()
      if (native) dropGone()
    },
    current: (): Snapshot => items[index].s,
    canBack: () => index > 0,
    canForward: () => index >= 0 && index < items.length - 1,
    /** Up to three recent pages other than `s`. */
    recentBut: (s: Snapshot) => recent.filter((x) => !onePage(x, s)).slice(0, 3),
    /** True when `is` holds for a page in the history or in 最近造訪. */
    lists: (is: (s: Snapshot) => boolean) => items.some((x) => is(x.s)) || recent.some(is),
    push(s: Snapshot) {
      append(s)
      leavePage('src:' + (s.kind === 'doc' ? s.ls : undefined), url(s))
      try { history.pushState(state(), '', url(s)); native = true } catch { native = false }
    },
    /** The current page becomes `s`, and every other entry with the same address and map style follows it. Entries that end up equal to their neighbour merge. */
    settle(s: Snapshot) {
      const cur = items[index], as = (x: Snapshot) => (url(x) === url(s) && x.mode === s.mode ? s : x)
      const next: Entry[] = []
      for (const x of items) {
        const y = { s: x === cur ? s : as(x.s), at: x.at }, last = next.at(-1)
        if (!last || !samePage(last.s, y.s)) next.push(y)
        else if (x === cur) next[next.length - 1] = y
      }
      items = next
      index = next.findIndex((x) => x.at === cur.at)
      recent = uniq(recent.map(as))
      // Keeps what the page stored in the entry (library/kept.ts).
      try { history.replaceState({ ...history.state, ...state() }, '', url(s)) } catch { /* a sandboxed frame has no history to write */ }
    },
    replaceUrl,
    /** One step back (-1) or forward (1). Returns the page to draw, or null when there is none or the browser history takes the step and reports it as a popstate. */
    step(direction: number): Snapshot | null {
      const i = index + direction
      if (i < 0 || i >= items.length) return null
      if (native) { history.go(items[i].at - items[index].at); return null }
      index = i
      replaceUrl(items[i].s)
      return items[i].s
    },
    /** The page a popstate lands on: the entry its state names, else the page of the address. `showing` is the page on the screen. */
    popped(state: EntryState | null, fromUrl: () => Snapshot | null, showing: Snapshot): Snapshot | null {
      const own = state?.saiV84 ? state : null
      const listed = own?.eng === eng ? items.find((x) => x.at === own.at) : undefined
      const s = listed?.s ?? fromUrl()
      // An entry without a state is new: the person typed an address, which drops the pages ahead.
      if (!own) items = items.slice(0, index + 1)
      if (!s) {
        // The address names no page, so the browser leaves its entry and each later Back is one page. A page opened just before has no entry yet, and takes this one.
        if (!own && samePage(showing, items[index].s)) history.back()
        else if (!own) { append(showing); native = true; replaceUrl(showing) }
        return null
      }
      if (own && own.eng !== eng) { eng = own.eng; items = [] }
      const cur = listed ?? { s: s.kind === 'doc' ? { kind: s.kind, doc: s.doc, lt: s.lt || null, ls: s.ls || null, lr: s.lr || null } : s, at: own?.at ?? items[index].at + 1 }
      if (!listed) items = [...items, cur].sort(byPlace)
      index = items.indexOf(cur)
      native = true
      if (!own) replaceUrl(s)
      return cur.s
    },
    /** Replaces every page with `to(page)`. */
    rewrite(to: (s: Snapshot) => Snapshot) {
      items = items.map((x) => ({ ...x, s: to(x.s) }))
      recent = uniq(recent.map(to))
    },
    save,
    /** Keeps the trail for the next page load in this tab. */
    store() {
      if (index < 0) return
      const { items, recent } = save()
      try { sessionStorage.setItem(STORED, JSON.stringify({ version: VERSION, eng, items, recent })) } catch { /* sessionStorage can throw when blocked or full. */ }
    },
  }
}
