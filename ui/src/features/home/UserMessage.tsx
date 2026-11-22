import { SentAttachments, type SentAttachment } from './attachments/MessageAttachments'
import type { StreamMessage } from './types'

/**
 * One user turn (UI-HCI-002), deliberately not Markdown-rendered: someone who
 * types `**bold**` or `#` meant those characters.
 */
export function UserMessage({ message }: { message: StreamMessage }) {
  const sent = Array.isArray(message.metadata?.attachments) ? (message.metadata.attachments as SentAttachment[]) : []
  return (
    <div className={`sai-msg sai-msg--user${message.pending ? ' is-pending' : ''}`}>
      <div className="sai-msg__body">{message.content}</div>
      {sent.length > 0 && <SentAttachments items={sent} />}
    </div>
  )
}
