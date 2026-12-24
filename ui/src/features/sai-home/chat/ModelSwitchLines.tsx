import { useTranslation } from 'react-i18next'
import { modelName, providerName } from '../../../lib/engineName'
import { switchReasonKey, switchesOf } from './modelSwitch'

/** A local engine by its own name, any other service by the model. */
const named = (provider: string, model: string) => provider === 'local_openai_compatible' ? providerName(provider, undefined, model) : modelName(model)

/** One line for each move to another model, with the reason: under a chat answer and under a region's 跨書整理. */
export function ModelSwitchLines({ raw, className }: { raw: unknown; className: string }) {
  const { t } = useTranslation('saiChat')
  return switchesOf(raw).map((s, i) => (
    <p key={i} className={className} role="note">
      {t('switch.line', { from: named(s.provider, s.from) || providerName(s.provider), to: named(s.toProvider, s.to) || t('switch.subscription'), reason: t(`switch.${switchReasonKey(s.reason)}`) })}
      {s.fewerSources && t('switch.fewerSources')}
    </p>
  ))
}
