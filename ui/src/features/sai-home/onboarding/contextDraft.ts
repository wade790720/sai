export type ChoiceKey = 'profile' | 'project' | 'preference'
export type Pick = { ids: string[]; other: string }
export type ContextDraft = { goal: string; picks: Record<ChoiceKey, Pick> }
export const emptyContextDraft = (): ContextDraft => ({
  goal: '',
  picks: { profile: { ids: [], other: '' }, project: { ids: [], other: '' }, preference: { ids: [], other: '' } },
})
