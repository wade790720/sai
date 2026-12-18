/*
 * AUDIT-CORR-001-D F01: a thread id cannot tell two blank conversations apart
 * (null === null), and a React effect cannot update a ref in time for a promise
 * that is already resolving, so navigation bumps its own generation counter
 * synchronously in the handler that leaves the conversation.
 *
 * AUDIT-CORR-001-E: a successful first message adopting the thread the backend
 * just created (null -> "thr_A") is the same conversation continuing; treating it
 * as a change left the composer disabled after the first reply.
 */

export interface ConversationOwnership {
  readonly requestSeq: number
  readonly conversationEpoch: number
  readonly threadId: string | null
}

export type OwnershipRejection =
  | 'superseded-request'
  | 'conversation-changed'
  | 'thread-changed'

export type ResponseDisposition =
  | { readonly apply: true }
  | { readonly apply: false; readonly reason: OwnershipRejection }

const APPLY: ResponseDisposition = { apply: true }

/**
 * `conversationEpoch` decides the null -> null case; `requestSeq` catches a
 * second send inside one conversation, and `threadId` a thread swap that left
 * the epoch alone.
 */
export function dispositionFor(
  captured: ConversationOwnership,
  current: ConversationOwnership,
): ResponseDisposition {
  if (captured.requestSeq !== current.requestSeq) {
    return { apply: false, reason: 'superseded-request' }
  }
  if (captured.conversationEpoch !== current.conversationEpoch) {
    return { apply: false, reason: 'conversation-changed' }
  }
  if (captured.threadId !== current.threadId) {
    return { apply: false, reason: 'thread-changed' }
  }
  return APPLY
}

/**
 * Hold exactly one per screen and route every ownership decision through it,
 * so "is this response still ours?" and "is the screen still waiting?" cannot
 * drift apart. `isReasoning()` is derived from whether an owning request is
 * outstanding: every path that abandons a conversation drops the pending
 * request in the same call that bumps the generation.
 */
export class ConversationLifecycle {
  private requestSeq = 0
  private conversationEpoch = 0
  private threadId: string | null = null
  private pending: ConversationOwnership | null = null

  current(): ConversationOwnership {
    return {
      requestSeq: this.requestSeq,
      conversationEpoch: this.conversationEpoch,
      threadId: this.threadId,
    }
  }

  isReasoning(): boolean {
    return this.pending !== null
  }

  /** Returns the token this request must carry to completion. */
  beginRequest(): ConversationOwnership {
    this.requestSeq += 1
    this.pending = this.current()
    return this.pending
  }

  owns(owned: ConversationOwnership): boolean {
    return dispositionFor(owned, this.current()).apply
  }

  /**
   * The same request adopting the thread the backend created for it
   * (AUDIT-CORR-001-E): the screen and the request's own identity move to the
   * server-assigned id together. A request that has lost ownership adopts nothing.
   */
  adopt(owned: ConversationOwnership, threadId: string): ConversationOwnership {
    if (!this.owns(owned)) return owned
    this.threadId = threadId
    const adopted = this.current()
    this.pending = adopted
    return adopted
  }

  settle(owned: ConversationOwnership): boolean {
    if (!this.owns(owned)) return false
    this.pending = null
    return true
  }

  switchTo(threadId: string | null): void {
    this.conversationEpoch += 1
    this.threadId = threadId
    this.pending = null
  }
}
