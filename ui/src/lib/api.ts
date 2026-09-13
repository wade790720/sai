/**
 * API layer for Sai UI.
 * Currently mock-backed. Replace implementations with HTTP calls later, e.g.:
 *   const BASE = import.meta.env.VITE_SAI_API ?? 'http://localhost:8787'
 */

import {
  INITIAL_SNAPSHOT,
  buildWorldState,
  mockReply,
  nowClock,
} from '../data/mock'
import type {
  ChatMessage,
  Decision,
  SaiEvent,
  SaiSnapshot,
  SaiStatus,
  UniverseId,
  WorldState,
} from '../types/sai'

let snapshot: SaiSnapshot = structuredClone(INITIAL_SNAPSHOT)

function clone<T>(value: T): T {
  return structuredClone(value)
}

export async function getSaiStatus(): Promise<SaiStatus> {
  return clone(snapshot.status)
}

export async function getWorldState(): Promise<WorldState> {
  return clone(snapshot.world)
}

export async function getEvents(): Promise<SaiEvent[]> {
  return clone(snapshot.events)
}

export async function getSnapshot(): Promise<SaiSnapshot> {
  return clone(snapshot)
}

export async function setActiveUniverse(universe: UniverseId): Promise<SaiSnapshot> {
  snapshot.world = buildWorldState(universe)
  snapshot.universes = snapshot.universes.map((u) => ({
    ...u,
    active: u.id === universe,
  }))
  const event: SaiEvent = {
    id: `e-${Date.now()}`,
    timestamp: nowClock(),
    label: `${universe[0].toUpperCase()}${universe.slice(1)} Universe activated`,
    kind: 'UNIVERSE_CHANGED',
  }
  snapshot.events = [event, ...snapshot.events].slice(0, 40)
  snapshot.decision = {
    ...snapshot.decision,
    message:
      universe === 'coding'
        ? 'Continue observing.'
        : universe === 'lol'
          ? 'League detected — standby coaching mode.'
          : 'Hold quiet observation.',
  }
  return clone(snapshot)
}

export async function togglePause(): Promise<SaiSnapshot> {
  const paused = snapshot.status.observation === 'paused'
  snapshot.status = {
    ...snapshot.status,
    status: paused ? 'online' : 'paused',
    observation: paused ? 'observing' : 'paused',
  }
  const event: SaiEvent = {
    id: `e-${Date.now()}`,
    timestamp: nowClock(),
    label: paused ? 'Observation resumed' : 'Observation paused',
    kind: paused ? 'SYSTEM_STARTED' : 'SYSTEM_STOPPED',
  }
  snapshot.events = [event, ...snapshot.events].slice(0, 40)
  return clone(snapshot)
}

export async function sendCommand(text: string): Promise<{
  snapshot: SaiSnapshot
  user: ChatMessage
  sai: ChatMessage
}> {
  const trimmed = text.trim()
  snapshot.status = { ...snapshot.status, observation: 'thinking' }

  const user: ChatMessage = {
    id: `u-${Date.now()}`,
    role: 'user',
    text: trimmed,
    timestamp: nowClock(),
  }

  // Simulate brief think latency for UI feel
  await new Promise((r) => setTimeout(r, 280))

  const sai: ChatMessage = {
    id: `s-${Date.now()}`,
    role: 'sai',
    text: mockReply(trimmed, snapshot.world),
    timestamp: nowClock(),
  }

  snapshot.messages = [...snapshot.messages, user, sai].slice(-40)
  snapshot.status = {
    ...snapshot.status,
    observation: snapshot.status.status === 'paused' ? 'paused' : 'observing',
  }

  const event: SaiEvent = {
    id: `e-${Date.now()}`,
    timestamp: nowClock(),
    label: 'Command received',
    kind: 'DECISION_CREATED',
  }
  snapshot.events = [event, ...snapshot.events].slice(0, 40)

  const decision: Decision = {
    ...snapshot.decision,
    message: sai.text.slice(0, 120),
    confidence: 0.78,
  }
  snapshot.decision = decision

  return { snapshot: clone(snapshot), user, sai }
}

export async function pushEvent(label: string, kind = 'CUSTOM'): Promise<SaiSnapshot> {
  const event: SaiEvent = {
    id: `e-${Date.now()}`,
    timestamp: nowClock(),
    label,
    kind,
  }
  snapshot.events = [event, ...snapshot.events].slice(0, 40)
  return clone(snapshot)
}

/** Reset mock store — useful for tests / hot reload isolation */
export function resetMockStore(): void {
  snapshot = structuredClone(INITIAL_SNAPSHOT)
}
