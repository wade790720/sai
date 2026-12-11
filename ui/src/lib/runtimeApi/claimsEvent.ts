
/** ClaimStore writes. The star map listens and refetches library claims. It does not poll. */
export const CLAIMS_CHANGED_EVENT = 'sai:claims'

export function claimsChanged() {
  if (typeof window !== 'undefined') window.dispatchEvent(new Event(CLAIMS_CHANGED_EVENT))
}
