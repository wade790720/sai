import { useTranslation } from 'react-i18next'
import { modelName, providerName } from '../../../lib/engineName'
import { switchReasonKey, switchesOf } from './modelSwitch'

/** One line for each move to another model, with the reason: under a chat answer and under a region's 精華. */
export function ModelSwitchLines({ raw, className }: { raw: unknown; className: string }) {
  const { t } = useTranslation('saiChat')
  return switchesOf(raw).map((s, i) => (
    <p key={i} className={className} role="note">
      {t('switch.line', { from: s.provider === 'local_openai_compatible' ? providerName(s.provider, undefined, s.from) : (modelName(s.from) || providerName(s.provider)), to: modelName(s.to) || t('switch.subscription'), reason: t(`switch.${switchReasonKey(s.reason)}`) })}
      {s.fewerSources && t('switch.fewerSources')}
    </p>
  ))
}
