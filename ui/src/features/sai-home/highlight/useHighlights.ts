import { createContext, use, useMemo } from 'react'
import type { Excerpt, runtimeUpdateHighlight } from '../../../lib/runtimeApi'
import type { HighlightFocus, HighlightView, SourceRef } from './HighlightStore'
import type { ConceptOption, DomainOption } from './model'

export type Patch = Omit<Parameters<typeof runtimeUpdateHighlight>[1], 'expected_revision'>

export interface HighlightState {
  items: Excerpt[]
  loaded: boolean
  concepts: ConceptOption[]
  domains: DomainOption[]
  inspecting: string | null
  viewing: HighlightView | null
  focus: HighlightFocus | null
}

export interface HighlightActions {
  refresh: () => Promise<void>
  reloadConcepts: () => Promise<void>
  landed: (ex: Excerpt, from: DOMRect | null) => void
  patch: (ex: Excerpt, patch: Patch) => Promise<boolean>
  remove: (ex: Excerpt) => Promise<boolean>
  inspect: (id: string | null) => void
  view: (v: HighlightView | null) => void
  clearFocus: () => void
  openSource: (src: SourceRef | Excerpt) => void
}

type HighlightStore = HighlightState & HighlightActions

// Two contexts: a component that only calls actions does not re-render when a note opens or the list changes.
export const StateCtx = createContext<HighlightState | null>(null)
export const ActionsCtx = createContext<HighlightActions | null>(null)

export function useHighlights(): HighlightStore {
  const state = use(StateCtx)
  const actions = use(ActionsCtx)
  if (!state || !actions) throw new Error('useHighlights needs HighlightProvider')
  return useMemo(() => ({ ...state, ...actions }), [state, actions])
}

export function useHighlightActions(): HighlightActions {
  const actions = use(ActionsCtx)
  if (!actions) throw new Error('useHighlightActions needs HighlightProvider')
  return actions
}
