import type { ConversationMessage } from '../../lib/runtimeApi'

/** Optimistic local rows carry no id from the server yet. */
export type StreamMessage = ConversationMessage & { pending?: boolean }
