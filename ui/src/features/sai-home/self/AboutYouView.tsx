import { useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { AboutYouNote } from './AboutYouNote'
import { SelfModelView } from './SelfModelView'
import './aboutYou.css'

const TABS = ['sai', 'you'] as const
type Tab = (typeof TABS)[number]

/**
 * 「關於你」: two tabs. 「Sai 認識的你」 (the default) is the Personal Context page as it was;
 * 「你認識的你」 is the person's own note. Both panels stay mounted, so switching never loses an unsaved edit.
 */
export function AboutYouView({ onStart, onOpenSettings }: { onStart?: () => void; onOpenSettings?: () => void }) {
  const { t } = useTranslation('saiSelf')
  const [tab, setTab] = useState<Tab>('sai')
  const refs = useRef<Record<Tab, HTMLButtonElement | null>>({ sai: null, you: null })

  const onKey = (e: KeyboardEvent) => {
    const i = TABS.indexOf(tab)
    const next = e.key === 'ArrowRight' ? TABS[(i + 1) % TABS.length]
      : e.key === 'ArrowLeft' ? TABS[(i - 1 + TABS.length) % TABS.length]
        : e.key === 'Home' ? TABS[0] : e.key === 'End' ? TABS[TABS.length - 1] : null
    if (!next) return
    e.preventDefault()
    setTab(next)
    refs.current[next]?.focus()
  }

  return (
    <div className="sn-about" style={{ ['--ce' as string]: PALETTES[readTheme()].memory }}>
      <header className="sn-g-head sn-about-head">
        <h1>{t('about.title')}</h1>
        <div role="tablist" aria-label={t('about.title')} className="sn-about-tabs" onKeyDown={onKey}>
          {TABS.map((k) => (
            <button key={k} ref={(el) => { refs.current[k] = el }} type="button" role="tab" id={`about-tab-${k}`}
              aria-selected={tab === k} aria-controls={`about-panel-${k}`} tabIndex={tab === k ? 0 : -1}
              onClick={() => setTab(k)}>
              {t(`about.tab.${k}`)}
            </button>
          ))}
        </div>
      </header>
      <div role="tabpanel" id="about-panel-sai" aria-labelledby="about-tab-sai" hidden={tab !== 'sai'}>
        <SelfModelView onStart={onStart} onOpenSettings={onOpenSettings} onOpenNote={() => { setTab('you'); refs.current.you?.focus() }} />
      </div>
      <div role="tabpanel" id="about-panel-you" aria-labelledby="about-tab-you" hidden={tab !== 'you'}>
        <AboutYouNote />
      </div>
    </div>
  )
}
