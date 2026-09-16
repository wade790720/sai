/**
 * Who owns the conversation a response is about to be written into.
 *
 * AUDIT-CORR-001-D F01 (frontend half). The backend guarantees a run appends
 * to the thread it started in; the UI has to make the matching promise about
 * what the user is *looking at*. Comparing the request sequence and the
 * thread id is not enough:
 *
 *   blank conversation (threadId === null)
 *     -> user sends the first message   (captured threadId === null)
 *     -> user presses "New" before the reply arrives
 *     -> the new blank conversation ALSO has threadId === null
 *     -> null === null, so the abandoned thread was restored into it
 *
 * A thread id cannot distinguish two different blank conversations, and a
 * React effect cannot update a ref in time for a promise that is already
 * resolving. So navigation carries its own generation counter, incremented
 * synchronously inside the action handler that abandons the conversation.
 *
 * AUDIT-CORR-001-E. That guard alone then broke the ordinary send loop,
 * because it has to serve two jobs at once:
 *
 *   A. reject a response whose conversation the user has left
 *   B. let a SUCCESSFUL first message adopt the thread the backend just
 *      created for it — null -> "thr_A" is the same conversation continuing,
 *      not a conversation change
 *
 * Treating (B) as a conversation change left `reasoning` true forever and
 * disabled the composer after the very first reply. So ownership is now held
 * by ConversationLifecycle, which models the whole request lifecycle in one
 * place instead of leaving the component to recombine the pieces correctly.
 *
 * Pure and dependency-free on purpose: this is the part that has to be
 * testable without a browser.
 */

export interface ConversationOwnership {
  /** Which send this was. A newer send supersedes an older one. */
  readonly requestSeq: number
  /** Which visible conversation this was. Bumped on every navigation. */
  readonly conversationEpoch: number
  /** Which thread was selected at send time; null for a blank conversation. */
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
 * May a resolved response still update the visible conversation?
 *
 * All three tokens must match. `conversationEpoch` is what makes the
 * null -> null case decidable; the other two are kept because they catch
 * things the epoch does not (a second send inside one conversation, and a
 * thread swap that somehow left the epoch alone).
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
 * The visible conversation's request lifecycle.
 *
 * SaiHome holds exactly one of these and routes every ownership decision
 * through it, so "is this response still ours?" and "is the screen still
 * waiting?" cannot drift apart. `isReasoning()` is derived from whether an
 * owning request is outstanding rather than tracked separately — which is
 * what makes a stranded spinner unrepresentable: every path that abandons a
 * conversation drops the pending request in the same call that bumps the
 * generation.
 */
export class ConversationLifecycle {
  private requestSeq = 0
  private conversationEpoch = 0
  private threadId: string | null = null
  /** The in-flight request that still owns the visible conversation. */
  private pending: ConversationOwnership | null = null

  /** Ownership of the conversation on screen right now. */
  current(): ConversationOwnership {
    return {
      requestSeq: this.requestSeq,
      conversationEpoch: this.conversationEpoch,
      threadId: this.threadId,
    }
  }

  /** Is the visible conversation waiting on a reply? */
  isReasoning(): boolean {
    return this.pending !== null
  }

  /** A new send. Returns the token this request must carry to completion. */
  beginRequest(): ConversationOwnership {
    this.requestSeq += 1
    this.pending = this.current()
    return this.pending
  }

  /** Does this response still own the visible conversation? */
  owns(owned: ConversationOwnership): boolean {
    return dispositionFor(owned, this.current()).apply
  }

  /**
   * The same request adopting the thread the backend created for it.
   *
   * This is job (B): a first message sent from a blank conversation comes
   * back with a server-assigned thread id, and both the screen and the
   * request's own identity move to it together. Refusing this is what broke
   * the send loop. A request that has already lost ownership adopts nothing.
   */
  adopt(owned: ConversationOwnership, threadId: string): ConversationOwnership {
    if (!this.owns(owned)) return owned
    this.threadId = threadId
    const adopted = this.current()
    this.pending = adopted
    return adopted
  }

  /**
   * The request finished. Returns whether its result may be applied; the
   * screen stops waiting only for a request that still owns it.
   */
  settle(owned: ConversationOwnership): boolean {
    if (!this.owns(owned)) return false
    this.pending = null
    return true
  }

  /**
   * The user moved to another conversation — new, opened, or deleted the one
   * they were looking at. Anything in flight loses ownership here, and the
   * screen is no longer the one waiting for it.
   */
  switchTo(threadId: string | null): void {
    this.conversationEpoch += 1
    this.threadId = threadId
    this.pending = null
  }
}
