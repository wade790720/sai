import { useTranslation } from 'react-i18next'
import { SentAttachments, type SentAttachment } from './attachments/MessageAttachments'
import type { StreamMessage } from './types'

/**
 * One user turn (UI-HCI-002), deliberately not Markdown-rendered: someone who
 * types `**bold**` or `#` meant those characters.
 */
export function UserMessage({ message }: { message: StreamMessage }) {
  const { t } = useTranslation('home')
  const sent = Array.isArray(message.metadata?.attachments) ? (message.metadata.attachments as SentAttachment[]) : []
  const about = (message.metadata?.about as { label?: unknown } | undefined)?.label
  return (
    <div className={`sai-msg sai-msg--user${message.pending ? ' is-pending' : ''}`}>
      {typeof about === 'string' && about && <div className="sai-msg__about">{t('about', { name: about })}</div>}
      <div className="sai-msg__body">{message.content}</div>
      {sent.length > 0 && <SentAttachments items={sent} />}
    </div>
  )
}
