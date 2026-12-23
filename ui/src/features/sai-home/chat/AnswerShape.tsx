import { useTranslation } from 'react-i18next'
import { Badge } from '../../../components/Badge'
import { Button } from '../../../components/Button'
import type { StreamMessage } from '../../home/types'
import { followUpsOf, mixOf } from './answerMix'

export function StoppedMark({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('saiChat')
  return message.metadata?.stopped ? <p className="sn-chat-stopped" data-testid="stopped"><Badge>{t('mix.stopped')}</Badge></p> : null
}

export function SourceMix({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('saiChat')
  // A stopped turn skips the citation step, so its saved mix would say the model alone answered.
  if (message.metadata?.stopped) return null
  const mix = mixOf(message.metadata?.source_mix)
  if (!mix) return null
  const cited = mix.parts.filter((p) => p.kind !== 'model')
  return (
    <div className="sn-chat-mix" data-testid="source-mix">
      <div className="sn-chat-mix-head">
        <span>{cited.length ? t('mix.cited', { count: cited.reduce((n, p) => n + p.count, 0) }) : t('mix.model')}</span>
        <div className="sn-chat-mix-bar" aria-hidden>
          {mix.parts.map((p) => <i key={p.kind} className={`is-${p.kind}`} style={{ flexGrow: p.count }} />)}
        </div>
      </div>
      {cited.length > 0 && (
        <ul className="sn-chat-mix-legend">
          {cited.map((p) => (
            <li key={p.kind}><i className={`is-${p.kind}`} aria-hidden />{`${t(`mix.${p.kind}`)} ${p.count}`}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function FollowUps({ message, onAsk }: { message: StreamMessage; onAsk?: (q: string) => void }) {
  const { t } = useTranslation('saiChat')
  const asks = onAsk ? followUpsOf(message.metadata?.follow_ups) : []
  if (!asks.length) return null
  return (
    <div className="sn-chat-asks" data-testid="follow-ups">
      <span>{t('mix.next')}</span>
      {asks.map((q) => <Button key={q} onClick={() => onAsk?.(q)}>{q}</Button>)}
    </div>
  )
}
