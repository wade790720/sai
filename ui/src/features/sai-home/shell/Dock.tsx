import { useTranslation } from 'react-i18next'

/** 'growth' and 'skills' have no dock button: they open from the orbit, Profile and Growth (M6a/M6b). 'video' opens from a link (M5). */
export type NextMode = 'home' | 'knowledge' | 'chat' | 'profile' | 'settings' | 'growth' | 'skills' | 'video' | 'docs'

type DockKey = Exclude<NextMode, 'growth' | 'skills' | 'video'> | 'search'

/** DEV-DOCS-PORTAL-001: the docs cell, shown only in a dev build outside the sandbox. */
const DOCS: [DockKey, string] = ['docs', 'M-5,-8 h7 l4,4 v12 h-11 z M2,-8 v4 h4 M-2.5,0 h5 M-2.5,3.5 h5']

const ICONS: [DockKey, string][] = [
  ['home', 'M0,-8 L8,0 L5,0 L5,8 L-5,8 L-5,0 L-8,0 Z'],
  // H-6: a small graph (a hub and three linked nodes); the old four strokes read as a close ✕.
  ['knowledge', 'M-2.2,0 a2.2,2.2 0 1 0 4.4,0 a2.2,2.2 0 1 0 -4.4,0 M-8,-6 a2,2 0 1 0 4,0 a2,2 0 1 0 -4,0 M4,-6 a2,2 0 1 0 4,0 a2,2 0 1 0 -4,0 M-1,6.5 a2,2 0 1 0 4,0 a2,2 0 1 0 -4,0 M-1.6,-1.5 L-4.6,-4.6 M1.6,-1.5 L4.6,-4.6 M0.4,2.2 L0.8,4.5'],
  ['chat', 'M-7,-6 h14 v9 h-8 l-4,4 v-4 h-2 z'],
  ['profile', 'M0,-8 a3.5,3.5 0 1 1 0,7 a3.5,3.5 0 1 1 0,-7 M-6.5,8 a6.5,5.5 0 0 1 13,0'],
  ['search', 'M-7,-2 a5,5 0 1 0 10,0 a5,5 0 1 0 -10,0 M1.6,1.6 L7,7'],
  ['settings', 'M0,-3 a3,3 0 1 1 0,6 a3,3 0 1 1 0,-6 M0,-8 v2.6 M0,8 v-2.6 M-8,0 h2.6 M8,0 h-2.6 M-5.6,-5.6 l1.8,1.8 M5.6,5.6 l-1.8,-1.8 M-5.6,5.6 l1.8,-1.8 M5.6,-5.6 l-1.8,1.8'],
]

/** The V4 dock. Knowledge is a zoom level of this page (M3). */
export function Dock({ mode, onMode, onSearch, docs = false }: { mode: NextMode; onMode: (mode: NextMode) => void; onSearch: () => void; docs?: boolean }) {
  const { t } = useTranslation('saiShell')
  const icons = docs ? [...ICONS.slice(0, 4), DOCS, ...ICONS.slice(4)] : ICONS
  const act = (key: DockKey) => {
    if (key === 'search') onSearch()
    else onMode(key)
  }
  return (
    <nav className="sn-dock" aria-label={t('nav.dock')}>
      {icons.map(([key, d]) => {
        const label = t(`nav.${key}`)
        const current = key === mode
        return (
          <button key={key} type="button" data-dock={key} className={`${current ? 'on' : ''} ${key === 'search' ? 'sep' : ''}`} aria-label={label} aria-current={current ? 'page' : undefined} onClick={() => act(key)}>
            <svg viewBox="-10 -10 20 20" aria-hidden><path d={d} /></svg>
            <span aria-hidden>{label}</span>
          </button>
        )
      })}
    </nav>
  )
}
