import type {
  ChatMessage,
  Decision,
  ModelInfo,
  ModuleInfo,
  SaiEvent,
  SaiSnapshot,
  SaiStatus,
  SystemHealth,
  Universe,
  UniverseId,
  WorldState,
  CoreNodeId,
} from '../types/sai'

export const UNIVERSES: Universe[] = [
  {
    id: 'general',
    name: 'General',
    description: 'Default cognitive context',
    active: false,
  },
  {
    id: 'coding',
    name: 'Coding',
    description: 'Development and tooling context',
    active: true,
  },
  {
    id: 'lol',
    name: 'LOL',
    description: 'League of Legends read-only coaching',
    active: false,
  },
  {
    id: 'marketing',
    name: 'Marketing',
    description: 'Ads and growth context',
    active: false,
  },
]

const INTERPRETATIONS: Record<UniverseId, string> = {
  coding:
    'User is currently working inside the Sai project. Coding Universe is active. No critical interruption detected.',
  lol: 'League context detected. Live client may be unavailable outside an active match. Standing by for read-only coaching.',
  marketing:
    'Marketing surfaces are in focus. Tracking campaign context without taking external actions.',
  general:
    'No specialist universe matched strongly. Sai remains in general observation mode.',
}

const APPS: Record<UniverseId, { app: string; window: string; process: string }> = {
  coding: {
    app: 'Visual Studio Code',
    window: 'Sai — Visual Studio Code',
    process: 'Code.exe',
  },
  lol: {
    app: 'League of Legends',
    window: 'League of Legends',
    process: 'League of Legends.exe',
  },
  marketing: {
    app: 'Chrome',
    window: 'Meta Ads Manager - Chrome',
    process: 'chrome.exe',
  },
  general: {
    app: 'Explorer',
    window: 'File Explorer',
    process: 'explorer.exe',
  },
}

export function buildWorldState(universe: UniverseId): WorldState {
  const app = APPS[universe]
  return {
    timestamp: new Date().toISOString(),
    activeUniverse: universe,
    user: {
      activity: `using:${app.app}`,
      focus: universe === 'lol' ? 'deep' : universe === 'coding' ? 'high' : 'medium',
      interruptibility: universe === 'lol' || universe === 'coding' ? 'low' : 'medium',
    },
    system: {
      activeApp: app.app,
      activeWindow: app.window,
      foregroundProcess: app.process,
    },
    interpretation: INTERPRETATIONS[universe],
  }
}

export const INITIAL_EVENTS: SaiEvent[] = [
  {
    id: 'e1',
    timestamp: '09:41',
    label: 'Coding Universe activated',
    kind: 'UNIVERSE_CHANGED',
  },
  {
    id: 'e2',
    timestamp: '09:42',
    label: 'Foreground application changed',
    kind: 'APP_CHANGED',
  },
  {
    id: 'e3',
    timestamp: '09:42',
    label: 'WorldState updated',
    kind: 'WORLD_STATE_UPDATED',
  },
  {
    id: 'e4',
    timestamp: '09:43',
    label: 'Decision generated',
    kind: 'DECISION_CREATED',
  },
]

export const INITIAL_DECISION: Decision = {
  message: 'Continue observing.',
  confidence: 0.82,
  interruption: 'L0_IGNORE',
  urgency: 0.2,
  impact: 0.35,
  novelty: 0.25,
}

export const INITIAL_MODEL: ModelInfo = {
  name: 'Mock Provider',
  provider: 'mock',
  role: 'Demo · Vision / Fast fallback',
  status: 'online',
}

export const INITIAL_STATUS: SaiStatus = {
  status: 'online',
  mode: 'guardian',
  observation: 'observing',
  version: '0.1.0',
}

export const INITIAL_HEALTH: SystemHealth = {
  perception: 'online',
  memory: 'online',
  model: 'online',
  eventBus: 'online',
}

export const MODULE_INFO: Record<CoreNodeId, ModuleInfo> = {
  core: {
    id: 'core',
    title: 'Sai Core',
    summary: 'Routes perception into universes, decisions, and memory.',
    details: [
      'Identity & Guardian Mode',
      'Universe Router',
      'Interrupt Manager',
      'Decision Orchestrator',
    ],
  },
  perception: {
    id: 'perception',
    title: 'Perception',
    summary: 'Senses active window, processes, and optional screen capture.',
    details: ['Active window', 'Foreground process', 'Process list', 'Screen capture interface'],
  },
  memory: {
    id: 'memory',
    title: 'Memory',
    summary: 'Five memory layers for continuity and learning.',
    details: [
      'Working Memory',
      'Episodic Memory',
      'Semantic Memory',
      'Procedural Memory',
      'Personal Model',
    ],
  },
  models: {
    id: 'models',
    title: 'Models',
    summary: 'Model router with local / cloud / mock providers.',
    details: ['Mock provider', 'Local OpenAI-compatible', 'Cloud adapters', 'Task-based routing'],
  },
  coding: {
    id: 'coding',
    title: 'Coding Universe',
    summary: 'Development context — editor, terminal, project focus.',
    details: ['Active file guess', 'Git branch (when available)', 'Thin coaching prompts'],
  },
  lol: {
    id: 'lol',
    title: 'LOL Universe',
    summary: 'Read-only League coaching via Live Client Data when available.',
    details: ['League detection', 'Live Client API', 'Mock fallback', 'No game control'],
  },
  marketing: {
    id: 'marketing',
    title: 'Marketing Universe',
    summary: 'Ads and analytics context (thin in v0.1).',
    details: ['Ads Manager detection', 'Campaign observation', 'Suggest-only'],
  },
  general: {
    id: 'general',
    title: 'General Universe',
    summary: 'Default observation when no specialist match exists.',
    details: ['Fallback routing', 'Low-urgency status', 'Standby suggestions'],
  },
}

export const INITIAL_MESSAGES: ChatMessage[] = [
  {
    id: 'm0',
    role: 'sai',
    text: 'Sai interface online. Ask what I am observing, or switch universes from the sidebar.',
    timestamp: '09:40',
  },
]

export const INITIAL_SNAPSHOT: SaiSnapshot = {
  status: INITIAL_STATUS,
  world: buildWorldState('coding'),
  decision: INITIAL_DECISION,
  model: INITIAL_MODEL,
  events: INITIAL_EVENTS,
  universes: UNIVERSES.map((u) => ({ ...u, active: u.id === 'coding' })),
  health: INITIAL_HEALTH,
  messages: INITIAL_MESSAGES,
}

export function mockReply(input: string, world: WorldState): string {
  const q = input.toLowerCase()
  if (q.includes('observ')) {
    return `I'm currently observing a ${world.activeUniverse} context. ${world.system.activeApp} is active and the ${world.activeUniverse} Universe is selected.`
  }
  if (q.includes('interrupt') || q.includes('why')) {
    return `Current interruption level is ${INITIAL_DECISION.interruption.replace('_', ' ')}. Focus is ${world.user.focus}; interruptibility is ${world.user.interruptibility}. I am staying quiet.`
  }
  if (q.includes('universe')) {
    return `Active Universe is ${world.activeUniverse}. Core routed here from foreground process ${world.system.foregroundProcess}.`
  }
  if (q.includes('model')) {
    return 'Model router is using Mock Provider in this UI shell. Backend can later expose local Qwen or other providers.'
  }
  return `Understood. In ${world.activeUniverse}, I see ${world.system.activeApp} (${world.system.foregroundProcess}). ${world.interpretation}`
}

export function nowClock(): string {
  const d = new Date()
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}
