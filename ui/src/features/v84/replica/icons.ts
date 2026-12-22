/** The 16px line icons of the sidebar, the breadcrumb and the page index, as SVG strings. */
export const ICON: Record<string, string> = {
  doc: '<svg class="i" viewBox="0 0 16 16"><path d="M4 2.5h5l3 3v8H4z"/><path d="M9 2.5v3h3M6 8.5h4M6 11h3"/></svg>',
  topic: '<svg class="i" viewBox="0 0 16 16"><path d="M6.2 2.5 5 13.5M11 2.5l-1.2 11M3 6h10.5M2.5 10H13"/></svg>',
  district: '<svg class="i" viewBox="0 0 16 16"><path d="M8 2 13.2 5v6L8 14 2.8 11V5z"/></svg>',
  city: '<svg class="i" viewBox="0 0 16 16"><circle cx="8" cy="8" r="5.5"/><path d="M2.5 8h11M8 2.5c1.8 1.8 1.8 9.2 0 11M8 2.5c-1.8 1.8-1.8 9.2 0 11"/></svg>',
  sun: '<svg class="i" viewBox="0 0 16 16"><circle cx="8" cy="8" r="3"/><path d="M8 1.5V3M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1 1M11.6 11.6l1 1M3.4 12.6l1-1M11.6 4.4l1-1"/></svg>',
  moon: '<svg class="i" viewBox="0 0 16 16"><path d="M13 9.6A5.5 5.5 0 0 1 6.4 3 5.5 5.5 0 1 0 13 9.6z"/></svg>',
  today: '<svg class="i" viewBox="0 0 16 16"><rect x="2.5" y="3" width="11" height="10" rx="2"/><path d="M2.5 9h3l1 1.5h3l1-1.5h3"/></svg>',
  chats: '<svg class="i" viewBox="0 0 16 16"><path d="M2.5 4.5a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v4.5a2 2 0 0 1-2 2H7l-3 2.5v-2.5h0a2 2 0 0 1-1.5-2z"/></svg>',
  lib: '<svg class="i" viewBox="0 0 16 16"><path d="M3 2.5h2.6v11H3zM6.8 2.5h2.6v11H6.8zM10.6 3.3l2.4-.6 1.9 10.3-2.4.5z"/></svg>',
  review: '<svg class="i" viewBox="0 0 16 16"><rect x="2.5" y="3.5" width="11" height="10" rx="2"/><path d="M2.5 6.5h11M5.5 2v3M10.5 2v3M6 10l1.4 1.4 2.6-2.6"/></svg>',
  self: '<svg class="i" viewBox="0 0 16 16"><circle cx="8" cy="5.5" r="2.5"/><path d="M3 13.5c.8-2.5 2.7-3.5 5-3.5s4.2 1 5 3.5"/></svg>',
  index: '<svg class="i" viewBox="0 0 16 16"><rect x="2" y="2" width="5" height="5" rx="1"/><rect x="9" y="2" width="5" height="5" rx="1"/><rect x="2" y="9" width="5" height="5" rx="1"/><rect x="9" y="9" width="5" height="5" rx="1"/></svg>',
  settings: '<svg class="i" viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.2"/><path d="M8 1.8v2M8 12.2v2M1.8 8h2M12.2 8h2M3.6 3.6l1.4 1.4M11 11l1.4 1.4M3.6 12.4 5 11M11 5l1.4-1.4"/></svg>',
}

const PAGEICON: Record<string, string> = { 'doc:letter': 'today', 'doc:chats': 'chats', 'doc:lib': 'lib', 'doc:review': 'review', 'doc:self': 'self', 'doc:settings': 'settings', city: 'city' }

/** The icon of a route such as `doc:lib` or `district:r_0`: the page's own, else its kind's, else the document icon. */
export const iconOf = (route: string): string => ICON[PAGEICON[route] || route.split(':')[0]] || ICON.doc
