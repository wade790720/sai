export type SaiRuntimeStatus = 'online' | 'paused' | 'offline'
export type ComponentHealth = 'online' | 'warning' | 'offline'
export type ObservationState = 'observing' | 'thinking' | 'waiting' | 'paused'
export type UniverseId = 'general' | 'coding' | 'lol' | 'marketing'
export type NavSection = 'overview' | 'activity' | 'memory' | 'models' | 'events' | 'logs' | 'settings'
export type CoreNodeId =
  | 'core'
  | 'perception'
  | 'memory'
  | 'models'
  | UniverseId

export interface SaiStatus {
  status: SaiRuntimeStatus
  mode: 'guardian' | 'assistant'
  observation: ObservationState
  version: string
}

export interface WorldState {
  timestamp: string
  activeUniverse: UniverseId
  user: {
    activity: string
    focus: string
    interruptibility: string
  }
  system: {
    activeApp: string
    activeWindow: string
    foregroundProcess: string
  }
  interpretation: string
}

export interface Universe {
  id: UniverseId
  name: string
  description: string
  active: boolean
}

export interface Decision {
  message: string
  confidence: number
  interruption: string
  urgency?: number
  impact?: number
  novelty?: number
}

export interface SaiEvent {
  id: string
  timestamp: string
  label: string
  kind: string
}

export interface ModelInfo {
  name: string
  provider: string
  role: string
  status: ComponentHealth
}

export interface SystemHealth {
  perception: ComponentHealth
  memory: ComponentHealth
  model: ComponentHealth
  eventBus: ComponentHealth
}

export interface ChatMessage {
  id: string
  role: 'user' | 'sai'
  text: string
  timestamp: string
}

export interface ModuleInfo {
  id: CoreNodeId
  title: string
  summary: string
  details: string[]
}

export interface SaiSnapshot {
  status: SaiStatus
  world: WorldState
  decision: Decision
  model: ModelInfo
  events: SaiEvent[]
  universes: Universe[]
  health: SystemHealth
  messages: ChatMessage[]
}
