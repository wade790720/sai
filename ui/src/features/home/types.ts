import type { ConversationMessage } from '../../lib/runtimeApi'

export type StreamMessage = ConversationMessage & { pending?: boolean }
