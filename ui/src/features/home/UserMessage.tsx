import type { StreamMessage } from './types'

/**
 * One user turn (UI-HCI-002): a quiet contained surface, deliberately not
 * Markdown-rendered — if someone types `**bold**` or a `#` they meant those
 * characters. Manual line breaks and long unbroken strings are preserved by
 * CSS rather than by transforming the text.
 */
export function UserMessage({ message }: { message: StreamMessage }) {
  return (
    <div className={`sai-msg sai-msg--user${message.pending ? ' is-pending' : ''}`}>
      <div className="sai-msg__body">{message.content}</div>
    </div>
  )
}
