import { useTranslation } from 'react-i18next'
import { Link } from '../../../components/Link'
import type { StandingState } from '../../../lib/runtimeApi'
import { autoGrowthReason } from '../../sai-home/knowledge/library/autoGrowth'

/** One line in place of a consent: the grant is paused, why, and where it resumes. */
export function StandingPaused({ problem }: { problem: StandingState['problem'] }) {
  const { t, i18n } = useTranslation('saiShell')
  return (
    <p className="lerr" role="status" data-testid="v85-standing-paused" data-reason={problem?.reason ?? ''}>
      {t('autoGrowth.paused')}{problem && t('autoGrowth.pausedWhy', { reason: autoGrowthReason(t, i18n.language, problem) })}{' '}
      <Link data-go="doc:settings">{t('autoGrowth.toSettings')}</Link>
    </p>
  )
}
