import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Tabs } from '../../../components/Tabs'
import { PALETTES, readTheme } from '../shell/orbitTheme'
import { AboutYouNote } from './AboutYouNote'
import { SelfModelView } from './SelfModelView'
import './aboutYou.css'

const TABS = ['sai', 'you'] as const
type Tab = (typeof TABS)[number]

/**
 * 「關於你」: two tabs. 「Sai 認識的你」 (the default) is the Personal Context page as it was;
 * 「你認識的你」 is the person's own note. Both panels stay mounted inside the one tab panel, so switching never loses an unsaved edit.
 */
export function AboutYouView({ onStart, onOpenSettings }: { onStart?: () => void; onOpenSettings?: () => void }) {
  const { t } = useTranslation('saiSelf')
  const [tab, setTab] = useState<Tab>('sai')
  const strip = useRef<HTMLDivElement>(null)
  const openNote = () => { setTab('you'); strip.current?.querySelector<HTMLElement>('[data-tab="you"]')?.focus() }

  return (
    <div className="sn-about" style={{ ['--ce' as string]: PALETTES[readTheme()].memory }}>
      <header className="sn-g-head sn-about-head">
        <h1>{t('about.title')}</h1>
      </header>
      <div ref={strip}>
        <Tabs tabs={TABS.map((k) => ({ id: k, label: t(`about.tab.${k}`) }))} value={tab} onChange={(id) => setTab(id as Tab)} label={t('about.title')}>
          <div id="about-panel-sai" hidden={tab !== 'sai'}>
            <SelfModelView onStart={onStart} onOpenSettings={onOpenSettings} onOpenNote={openNote} />
          </div>
          <div id="about-panel-you" hidden={tab !== 'you'}>
            <AboutYouNote />
          </div>
        </Tabs>
      </div>
    </div>
  )
}
