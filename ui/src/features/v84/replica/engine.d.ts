export type ReplicaPanel = 'chat' | 'settings' | 'library' | 'knowledge'

export interface ReplicaConcept {
  label: string
  description: string
  confirmed: boolean
  sources: string[]
}

/** What the prototype engine reads from the runtime. Everything not listed here is the prototype's MOCK data. */
export interface ReplicaAdapter {
  dateline: string
  greeting: string
  /** Escaped HTML for the real sections of today's letter. */
  todayHTML: string
  /** Largest first. They replace the knowledge-side districts of the prototype, in order. */
  domains: { id: string; label: string; count: number; unit: string; concepts: { id: string; label: string; n: number }[] }[]
  concept(id: string): ReplicaConcept | undefined
  threads(): { id: string; title: string; when: string }[]
  openChat(id: string): void
  send(text: string): void
  search(): void
  openPanel(kind: Exclude<ReplicaPanel, 'chat'>): void
  onView(): void
  onTheme(theme: 'light' | 'dark'): void
}

export interface ReplicaHandle {
  go(route: string): Promise<void>
  destroy(): void
}

export function startReplica(root: HTMLElement, adapter: ReplicaAdapter): ReplicaHandle
