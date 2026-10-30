import { useTranslation } from 'react-i18next'
import { Dock, type NextMode } from '../sai-home/shell/Dock'
import { openGlobalSearch } from '../search/openGlobalSearch'
import { DevDocsView } from './DevDocsView'

/** The existing V4 Docs shell, without conversation, daily, onboarding or runtime startup effects. */
export function StandaloneDevDocs({ onMode }: { onMode: (mode: NextMode) => void }) {
  const { t } = useTranslation('saiShell')
  return <div className="sn-root mode-docs" data-testid="standalone-v4-docs">
    <DevDocsView />
    <header className="sn-top">
      <b className="sn-brand">Sai</b>
      <nav className="sn-crumbs" aria-label={t('nav.label')}>
        <span><button type="button" onClick={() => onMode('home')}>{t('nav.home')}</button></span>
        <span><i aria-hidden>›</i><b>{t('nav.docs')}</b></span>
      </nav>
    </header>
    <Dock mode="docs" docs onMode={onMode} onSearch={openGlobalSearch} />
  </div>
}
