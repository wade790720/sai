import { leavePage } from '../library/kept.ts'
import type { Snapshot } from './routes.ts'

/** One visited page; `at` is its position in the browser history, counted from the first page. */
export interface Entry { s: Snapshot; at: number }
/** 最近造訪 and the ← → history as one engine hands them to the next, with stored region ids. */
export interface SavedTrail { eng: string; index: number; nativeHistory: boolean; items: Entry[]; recent: Snapshot[] }

export const samePage = (a: Snapshot, b: Snapshot): boolean => JSON.stringify(a) === JSON.stringify(b)
const page = (s: Snapshot): Snapshot => (s.kind === 'doc' && s.ls ? { ...s, ls: s.ls.split('?')[0] } : s)
/** 最近造訪 lists pages: two passages of one source are one. */
const onePage = (a: Snapshot, b: Snapshot): boolean => samePage(page(a), page(b))
const uniq = (list: Snapshot[]) => list.filter((x, i) => list.findIndex((y) => onePage(y, x)) === i)

export type Trail = ReturnType<typeof createTrail>

/** The pages visited in this tab, mirrored into the browser history. `eng` marks the history entries this engine and its successors wrote. */
export function createTrail(eng: string, url: (s: Snapshot) => string) {
  let items: Entry[] = [], index = -1, recent: Snapshot[] = [], native = false
  const state = () => ({ saiV84: true, eng, at: items[index].at })
  const replaceUrl = (s: Snapshot) => {
    try { history.replaceState(state(), '', url(s)) } catch { /* a sandboxed frame has no history to write */ }
  }

  return {
    /** Starts at `initial`, after the pages of the engine before this one that `known` still finds. */
    start(initial: Snapshot, saved: SavedTrail | undefined, known: (s: Snapshot) => Snapshot | null) {
      const cur: Entry = { s: initial, at: saved ? saved.items[saved.index].at : 0 }
      items = saved ? saved.items.flatMap((x, i) => { if (i === saved.index) return [cur]; const s = known(x.s); return s ? [{ ...x, s }] : [] }) : [cur]
      index = items.indexOf(cur)
      if (saved) {
        recent = saved.recent.flatMap((s) => known(s) ?? [])
        native = saved.nativeHistory
      }
    },
    current: (): Snapshot => items[index].s,
    canBack: () => index > 0,
    canForward: () => index >= 0 && index < items.length - 1,
    /** Up to three recent pages other than `s`. */
    recentBut: (s: Snapshot) => recent.filter((x) => !onePage(x, s)).slice(0, 3),
    /** True when `is` holds for a page in the history or in 最近造訪. */
    lists: (is: (s: Snapshot) => boolean) => items.some((x) => is(x.s)) || recent.some(is),
    /** A new page after the current one; the pages ahead of it are dropped. */
    push(s: Snapshot) {
      const old = items[index]
      items = [...items.slice(0, index + 1), { s, at: old.at + 1 }]
      index++
      recent = uniq([old.s, ...recent]).slice(0, 8)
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
    /** The page a popstate lands on: the entry its state names, else the page of the address. */
    popped(popState: { saiV84?: boolean; eng?: string; at?: number } | null, fromUrl: () => Snapshot | null): Snapshot | null {
      const at = popState?.saiV84 && popState.eng === eng ? popState.at ?? null : null, i = at === null ? -1 : items.findIndex((x) => x.at === at), s = i < 0 ? fromUrl() : items[i].s
      if (!s) return null
      if (at !== null && i < 0) items = [...items, { s: s.kind === 'doc' ? { kind: s.kind, doc: s.doc, lt: s.lt || null, ls: s.ls || null, lr: s.lr || null } : s, at }].sort((a, b) => a.at - b.at)
      index = Math.max(0, items.findIndex((x) => (at === null ? samePage(x.s, s) : x.at === at)))
      return s
    },
    /** Replaces every page with `to(page)`. */
    rewrite(to: (s: Snapshot) => Snapshot) {
      items = items.map((x) => ({ ...x, s: to(x.s) }))
      recent = uniq(recent.map(to))
    },
    save: (portable: (s: Snapshot) => Snapshot): SavedTrail => ({ eng, index, nativeHistory: native, items: items.map((x) => ({ ...x, s: portable(x.s) })), recent: recent.map(portable) }),
  }
}
