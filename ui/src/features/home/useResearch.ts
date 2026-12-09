import { createContext, use } from 'react'
import type { SearchStatus } from '../../lib/runtimeApi'

export type ResearchUi = {
  armed: boolean
  setArmed: (on: boolean) => void
  /** client_turn_id of the send in flight, if any. */
  activeKey: string | null
  /** LIVING-004C: this send's explicit web-search choice (default: existing sources only). */
  searchChoice: 'existing' | 'web'
  setSearchChoice: (c: 'existing' | 'web') => void
  /** null until known; search is offered only when `available`. */
  searchStatus: SearchStatus | null
}

const ResearchContext = createContext<ResearchUi | null>(null)
export const ResearchProvider = ResearchContext.Provider
export const useResearch = () => use(ResearchContext)
