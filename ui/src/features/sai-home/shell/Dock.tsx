import { useTranslation } from 'react-i18next'

/** 'growth' and 'skills' have no dock button: they open from the orbit, Profile and Growth (M6a/M6b). 'video' opens from a link (M5). */
export type NextMode = 'home' | 'knowledge' | 'chat' | 'profile' | 'settings' | 'growth' | 'skills' | 'video'

type DockKey = Exclude<NextMode, 'growth' | 'skills' | 'video'> | 'search'

const ICONS: [DockKey, string][] = [
  ['home', 'M0,-8 L8,0 L5,0 L5,8 L-5,8 L-5,0 L-8,0 Z'],
  ['knowledge', 'M-6,-4 L0,0 L6,-6 M0,0 L5,6 M0,0 L-5,6'],
  ['chat', 'M-7,-6 h14 v9 h-8 l-4,4 v-4 h-2 z'],
  ['profile', 'M0,-8 a3.5,3.5 0 1 1 0,7 a3.5,3.5 0 1 1 0,-7 M-6.5,8 a6.5,5.5 0 0 1 13,0'],
  ['search', 'M-7,-2 a5,5 0 1 0 10,0 a5,5 0 1 0 -10,0 M1.6,1.6 L7,7'],
  ['settings', 'M0,-3 a3,3 0 1 1 0,6 a3,3 0 1 1 0,-6 M0,-8 v2.6 M0,8 v-2.6 M-8,0 h2.6 M8,0 h-2.6 M-5.6,-5.6 l1.8,1.8 M5.6,5.6 l-1.8,-1.8 M-5.6,5.6 l1.8,-1.8 M5.6,-5.6 l-1.8,1.8'],
]

/** The V4 dock. Knowledge is a zoom level of this page (M3). */
export function Dock({ mode, onMode, onSearch }: { mode: NextMode; onMode: (mode: NextMode) => void; onSearch: () => void }) {
  const { t } = useTranslation('saiShell')
  const act = (key: DockKey) => {
    if (key === 'search') onSearch()
    else onMode(key)
  }
  return (
    <nav className="sn-dock" aria-label={t('nav.dock')}>
      {ICONS.map(([key, d]) => {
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
