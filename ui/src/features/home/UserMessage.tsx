import { SentAttachments, type SentAttachment } from './attachments/MessageAttachments'
import type { StreamMessage } from './types'

/**
 * One user turn (UI-HCI-002): a quiet contained surface, deliberately not
 * Markdown-rendered — if someone types `**bold**` or a `#` they meant those
 * characters. Manual line breaks and long unbroken strings are preserved by
 * CSS rather than by transforming the text.
 */
export function UserMessage({ message }: { message: StreamMessage }) {
  // RUNTIME-CHAT-003D: summaries of what this turn carried (persisted by the runtime).
  const sent = Array.isArray(message.metadata?.attachments) ? (message.metadata.attachments as SentAttachment[]) : []
  return (
    <div className={`sai-msg sai-msg--user${message.pending ? ' is-pending' : ''}`}>
      <div className="sai-msg__body">{message.content}</div>
      {sent.length > 0 && <SentAttachments items={sent} />}
    </div>
  )
}
