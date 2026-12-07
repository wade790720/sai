import { useTranslation } from 'react-i18next'
import { Button } from '../../../components/Button'
import type { StreamMessage } from '../../home/types'
import { followUpsOf, mixOf } from './answerMix'

export function AnswerShape({ message, onAsk }: { message: StreamMessage; onAsk?: (q: string) => void }) {
  const { t } = useTranslation('saiChat')
  const mix = mixOf(message.metadata?.source_mix)
  const asks = onAsk ? followUpsOf(message.metadata?.follow_ups) : []
  if (!mix && !asks.length) return null
  return (
    <div className="sn-chat-shape">
      {mix && (
        <div className="sn-chat-mix" data-testid="source-mix">
          <div className="sn-chat-mix-bar" aria-hidden>
            {mix.parts.map((p) => <i key={p.kind} className={`is-${p.kind}`} style={{ flexGrow: p.count }} />)}
          </div>
          <ul className="sn-chat-mix-legend">
            {mix.parts[0].kind !== 'model' && <li>{t('mix.cited')}</li>}
            {mix.parts.map((p) => (
              <li key={p.kind}><i className={`is-${p.kind}`} aria-hidden />{t(`mix.${p.kind}`)}{p.kind === 'model' ? '' : ` ${p.count}`}</li>
            ))}
          </ul>
        </div>
      )}
      {asks.length > 0 && (
        <div className="sn-chat-asks" data-testid="follow-ups">
          <span>{t('mix.next')}</span>
          {asks.map((q) => <Button key={q} onClick={() => onAsk?.(q)}>{q}</Button>)}
        </div>
      )}
    </div>
  )
}
