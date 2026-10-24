/** The turn the Home answer card shows: the last question and, once it arrived, Sai's reply to it. */
export function lastTurn<M extends { role: string }>(messages: M[]): { question: M | null; answer: M | null } {
  let q = -1
  for (let i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'USER') { q = i; break }
  if (q < 0) return { question: null, answer: null }
  const after = messages.slice(q + 1).filter((m) => m.role !== 'USER')
  return { question: messages[q], answer: after.length ? after[after.length - 1] : null }
}
