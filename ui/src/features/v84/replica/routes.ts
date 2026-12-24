import type { LibraryRoute, LibraryView, ReplicaLibrary } from './engine'

/** One page as the history keeps it. Two snapshots are the same page when their JSON is equal, so the key order of each shape is fixed. */
export type Snapshot =
  | { kind: 'city'; d: string | null; selected: string | null; mode?: string }
  | { kind: 'district'; d: string; mode?: string }
  | { kind: 'topic'; t: string; mode?: undefined }
  | { kind: 'doc'; doc: string; lt?: string | null; ls?: string | null; lr?: string | null; mode?: undefined }

/** A region of the map, as far as routing reads it. */
export interface MapNode { id: string; l: string; rid?: string; lkey?: string; topics: [string, ...unknown[]][] }
/** A concept or refined document drawn on the map: its name, its region's map id and, for a refined document, the document id. */
export interface MapTopic { l: string; d: string; rf: string }

/** What routing reads from the map and the Library. */
export interface RouteWorld {
  text(key: string, vars?: Record<string, unknown>): string
  node(id: string | null | undefined): MapNode | undefined
  /** Map id (`r_0`) of a region's stored id. */
  mapId: Record<string, string>
  topics: Record<string, MapTopic>
  library: ReplicaLibrary
  /** The focused region and concept, and the region selected on the star map. */
  focus(): { d: string | null; t: string | null; selected: string | null }
}

export const LIBDOCS: ReadonlySet<string> = new Set(['lib', 'shelf', 'src', 'reorg', 'refined'])

/** Splits `kind:id` at the first colon; an id may hold colons. */
export const part = (route: string): [string, string] => {
  const i = route.indexOf(':')
  return i < 0 ? [route, ''] : [route.slice(0, i), route.slice(i + 1)]
}

export const libRoute = (view: string, id: string | null): LibraryRoute =>
  ({ view: view as LibraryView, shelf: view === 'shelf' ? id : null, source: view === 'src' ? id : null, domain: null, refined: view === 'refined' ? id : null })

/** The route string of a snapshot: `city`, `district:<id>`, `topic:<id>`, `shelf:<key>`, `src:<key>`, `refined:<id>` or `doc:<page>`. */
export const routeOf = (s: Snapshot): string =>
  s.kind === 'city' ? 'city'
    : s.kind === 'district' ? 'district:' + s.d
    : s.kind === 'topic' ? 'topic:' + s.t
    : s.doc === 'shelf' ? 'shelf:' + s.lt
    : s.doc === 'src' ? 'src:' + s.ls
    : s.doc === 'refined' ? 'refined:' + s.lr
    : 'doc:' + s.doc

interface RouteDef {
  /** The address of the page. */
  url(id: string, w: RouteWorld): string
  /** The page − goes to; null at the top, or while the Library has not loaded. */
  parent(id: string, w: RouteWorld): string | null
  /** The page + goes to, when there is exactly one. */
  child?(id: string, w: RouteWorld): string | null
  label(id: string, w: RouteWorld): string
}

/** The address of each page that takes no id. */
const DOC_URL: Record<string, string> = {
  letter: '#/today', chats: '#/conversations', review: '#/review', lib: '#/library', reorg: '#/library/reorg', self: '#/self', settings: '#/settings',
}
const PAGE_AT = new Map(Object.entries(DOC_URL).map(([doc, url]) => [url.slice(1), doc]))

const enc = encodeURIComponent
/** A region's stored id, which is what an address and a saved history carry; a map id that names no region stays as it is. */
const storedId = (w: RouteWorld, id: string | null | undefined) => w.node(id)?.rid || id
const libraryLabel = (w: RouteWorld, view: string, id: string) => {
  const c = w.library.crumbs(libRoute(view, id))
  return c.length ? c[c.length - 1].label : w.text('docName.lib')
}

const ROUTES: Record<string, RouteDef> = {
  city: {
    url: () => '#/atlas',
    parent: () => null,
    child: (_, w) => { const { selected } = w.focus(); return selected ? 'district:' + selected : null },
    label: (_, w) => w.text('map.starMap'),
  },
  district: {
    url: (id, w) => '#/atlas/' + enc(String(storedId(w, id))),
    parent: () => 'city',
    child: (id, w) => {
      const d = w.node(id)
      if (!d) return null
      const ft = w.focus().t, own = ft !== null && w.topics[ft]?.d === id ? ft : d.topics.length === 1 ? d.topics[0][0] : null
      return own ? 'topic:' + own : !d.topics.length && d.lkey ? 'shelf:' + d.lkey : null
    },
    label: (id, w) => w.node(id)?.l || w.text('map.area'),
  },
  topic: {
    url: (id, w) => '#/atlas/' + enc(String(storedId(w, w.topics[id]?.d || ''))) + '/' + enc(id),
    parent: (id, w) => (w.topics[id] ? 'district:' + w.topics[id].d : 'city'),
    label: (id, w) => w.topics[id]?.l || w.text('crumb.topic'),
  },
  doc: {
    url: (id) => (Object.hasOwn(DOC_URL, id) ? DOC_URL[id] : '#/today'),
    parent: (id) => (id === 'reorg' ? 'doc:lib' : null),
    label: (id, w) => (id === 'lib' ? w.text('docName.lib') : LIBDOCS.has(id) ? libraryLabel(w, id, id) : w.text('docName.' + id, { defaultValue: w.text('docName.today') })),
  },
  shelf: {
    url: (id) => '#/library/shelf/' + enc(id),
    parent: () => 'doc:lib',
    child: (id, w) => { const first = w.library.around(libRoute('shelf', id)).first; return first ? 'src:' + first : null },
    label: (id, w) => libraryLabel(w, 'shelf', id),
  },
  src: {
    url: (id) => '#/library/source/' + enc(id),
    parent: (id, w) => { const a = w.library.around(libRoute('src', id)); return !a.ready ? null : a.shelf ? 'shelf:' + a.shelf : 'doc:lib' },
    child: (id, w) => { const refined = w.library.around(libRoute('src', id)).refined; return refined ? 'refined:' + refined : null },
    label: (id, w) => libraryLabel(w, 'src', id),
  },
  refined: {
    url: (id) => '#/library/refined/' + enc(id),
    parent: (id, w) => { const a = w.library.around(libRoute('refined', id)); return !a.ready ? null : a.source ? 'src:' + a.source : a.shelf ? 'shelf:' + a.shelf : 'doc:lib' },
    label: (id, w) => libraryLabel(w, 'refined', id),
  },
}

export interface Routes {
  parentOf(route: string): string | null
  childOf(route: string): string | null
  /** The name of a page in the breadcrumb. */
  label(route: string): string
  /** The name of a page in the tab title and in 最近造訪. */
  title(s: Snapshot): string
  url(s: Snapshot): string
  /** The page an address names; null when it names none. */
  fromUrl(hash: string): Snapshot | null
  /** A snapshot of an earlier map, with stored region ids, as this map knows it; null when its page is gone. */
  known(s: Snapshot): Snapshot | null
  /** A region's stored id from its map id. */
  sid(id: string | null | undefined): string | null | undefined
  /** A snapshot with stored region ids, for the map drawn next. */
  portable(s: Snapshot): Snapshot
  /** The concept or refined-document node the map draws for a refined document. */
  drawnRefined(id: string | null | undefined): MapTopic | undefined
}

export function createRoutes(w: RouteWorld): Routes {
  const def = (route: string): [RouteDef | undefined, string, string] => { const [k, id] = part(route); return [Object.hasOwn(ROUTES, k) ? ROUTES[k] : undefined, id, k] }
  const drawnRefined = (id: string | null | undefined) => Object.values(w.topics).find((t) => t.rf && t.rf === id)
  const label = (route: string) => { const [d, id, k] = def(route); return d ? d.label(id, w) : libraryLabel(w, k, id) }
  const url = (s: Snapshot) => {
    const [d, id] = def(routeOf(s))
    return d!.url(id, w) + (s.kind === 'city' && s.selected ? '?selected=' + enc(String(storedId(w, s.selected))) : '')
  }

  /** The address is typed or pasted by a person, so nothing in it is trusted: it is split before it is decoded, and an id is looked up as an own key only. */
  function fromUrl(hash: string): Snapshot | null {
    const [path, query = ''] = hash.slice(1).split('?')
    if (!path.startsWith('/')) return null
    const page = PAGE_AT.get(path)
    if (page) return { kind: 'doc', doc: page }
    let seg: string[]
    try {
      seg = path.slice(1).split('/').map(decodeURIComponent)
    } catch {
      // A stray % does not decode. The address then names no page, and the engine opens the page it starts on.
      return null
    }
    if (seg[0] === 'library' && seg[2]) {
      if (seg[1] === 'shelf') return { kind: 'doc', doc: 'shelf', lt: seg[2] }
      if (seg[1] === 'source') return { kind: 'doc', doc: 'src', ls: seg[2] }
      if (seg[1] === 'refined') return { kind: 'doc', doc: 'refined', lr: seg[2] }
    }
    if (seg[0] === 'conversations' && seg.length > 1) return { kind: 'doc', doc: 'chats' }
    if (!path.startsWith('/atlas')) return null
    const p = seg.filter(Boolean), sel = new URLSearchParams(query).get('selected'), d = w.focus().d, mapId = (id: string) => (Object.hasOwn(w.mapId, id) ? w.mapId[id] : id)
    if (p.length === 1) return { kind: 'city', d, selected: sel && mapId(sel), mode: 'star' }
    const region = mapId(p[1])
    if (p.length === 2 && w.node(region)) return { kind: 'district', d: region }
    if (p.length === 3 && Object.hasOwn(w.topics, p[2])) return { kind: 'topic', t: p[2] }
    return { kind: 'city', d, selected: null, mode: 'star' }
  }

  function known(s: Snapshot): Snapshot | null {
    if (s.kind === 'city') return { ...s, d: w.focus().d, selected: (s.selected && w.mapId[s.selected]) || null }
    if (s.kind === 'district') return w.mapId[s.d] ? { ...s, d: w.mapId[s.d] } : null
    if (s.kind === 'topic') { const t = [s.t, String(s.t).split('~')[0]].find((k) => w.topics[k]); return t ? { ...s, t } : null }
    // A tab may still list a page that an update of Sai removed.
    if (!LIBDOCS.has(s.doc) && !Object.hasOwn(DOC_URL, s.doc)) return null
    return LIBDOCS.has(s.doc) && w.library.gone?.({ view: s.doc, shelf: s.lt, source: s.ls, domain: null, refined: s.lr } as LibraryRoute) ? null : s
  }

  return {
    parentOf: (route) => { const [d, id] = def(route); return d ? d.parent(id, w) : 'city' },
    childOf: (route) => { const [d, id] = def(route); return d?.child ? d.child(id, w) : null },
    label,
    title: (s) =>
      s.kind === 'city' && s.selected ? w.text('map.starMap') + ' · ' + (w.node(s.selected)?.l || w.text('crumb.select'))
        : s.kind === 'doc' && s.doc === 'refined' && drawnRefined(s.lr) ? drawnRefined(s.lr)!.l
        : label(routeOf(s)),
    url,
    fromUrl,
    known,
    sid: (id) => storedId(w, id),
    portable: (s) => ({ ...s, d: storedId(w, (s as { d?: string | null }).d), selected: storedId(w, (s as { selected?: string | null }).selected) }) as Snapshot,
    drawnRefined,
  }
}
