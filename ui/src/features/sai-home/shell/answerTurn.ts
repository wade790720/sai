/** The turn the Home answer card shows: the last question and, once it arrived, Sai's reply to it. */
export function lastTurn<M extends { role: string }>(messages: M[]): { question: M | null; answer: M | null } {
  let q = -1
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'USER') { q = i; break }
  if (q < 0) return { question: null, answer: null }
  const after = messages.slice(q + 1).filter((m) => m.role !== 'USER')
  return { question: messages[q], answer: after.length ? after[after.length - 1] : null }
}

/** The answer card shows the thread, newest last, capped so a long thread stays light; Chat has the rest. */
export const PANEL_MESSAGES = 12
export const recentMessages = <M,>(messages: M[]): M[] => messages.slice(-PANEL_MESSAGES)

/** The card shows only once its thread has a question or a reply in progress; until then the center composer stays. */
export function answerShown(open: boolean, messages: { role: string }[], reasoning: boolean): boolean {
  return open && (reasoning || lastTurn(messages).question !== null)
}

/** The card's own input continues the card's thread: never a send that would start a new one. */
export function canContinue(c: { threadId: string | null; reasoning: boolean; input: string }): boolean {
  return c.threadId !== null && !c.reasoning && c.input.trim() !== ''
}
