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
  /** The floating sticky note over a mark or pin on screen (chat, video transcript). */
  viewing: HighlightView | null
  focus: HighlightFocus | null
}

export interface HighlightActions {
  refresh: () => Promise<void>
  /** Re-read the concepts and domains (after the person made a concept). */
  reloadConcepts: () => Promise<void>
  /** A highlight was just saved: show it, fly it to the Knowledge dock icon, then say +1. */
  landed: (ex: Excerpt, from: DOMRect | null) => void
  patch: (ex: Excerpt, patch: Patch) => Promise<boolean>
  remove: (ex: Excerpt) => Promise<boolean>
  /** The full side inspector: Knowledge, Ctrl+K / ?highlight= links, and highlights whose source is gone. */
  inspect: (id: string | null) => void
  view: (v: HighlightView | null) => void
  clearFocus: () => void
  /** Chat: the message in its thread. Video: the in-Sai video page at t_start. Web: the highlight card (its link opens the page). */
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

/** The actions alone; stable across highlight changes. */
export function useHighlightActions(): HighlightActions {
  const actions = use(ActionsCtx)
  if (!actions) throw new Error('useHighlightActions needs HighlightProvider')
  return actions
}
