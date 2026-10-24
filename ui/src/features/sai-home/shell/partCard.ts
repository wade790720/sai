import type { PartId } from './useHomeLive'

/**
 * The labelled sections of a part's info card (the V4 prototype's inspector).
 * "How it works" is shown only where this build has a real rule to describe;
 * Knowledge and Sources have none in the prototype either.
 */
const HAS_HOW: readonly PartId[] = ['memory', 'experience', 'projects', 'skills']

export interface CardSection { label: string; text: string; how?: true }

/** saiShell keys: a section's label, then its text. */
export function cardSections(part: PartId): CardSection[] {
  return [
    { label: 'card.what', text: `what.${part}` },
    { label: 'card.why', text: `why.${part}` },
    ...(HAS_HOW.includes(part) ? [{ label: 'card.how', text: `how.${part}`, how: true as const }] : []),
  ]
}
