import { useTranslation } from 'react-i18next'
import { providerName, shortName } from '../../../lib/engineName'
import { switchReasonKey, switchesOf } from './modelSwitch'

/** One line for each move to another model, with the reason: under a chat answer and under a region's 跨書整理. */
export function ModelSwitchLines({ raw, className }: { raw: unknown; className: string }) {
  const { t } = useTranslation('saiChat')
  return switchesOf(raw).map((s, i) => (
    <p key={i} className={className} role="note">
      {t('switch.line', { from: shortName(s.provider, s.from, s.local) || providerName(s.provider), to: shortName(s.toProvider, s.to, s.toLocal) || t('switch.subscription'), reason: t(`switch.${switchReasonKey(s.reason)}`) })}
      {s.fewerSources && t('switch.fewerSources')}
    </p>
  ))
}
