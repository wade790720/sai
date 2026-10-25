export type DocStatus =
  | 'verified'
  | 'exists-unverified'
  | 'partial'
  | 'mock'
  | 'broken'
  | 'planned'
  | 'not-implemented'
  | 'available'
  | 'prototype'
  | string

export interface DocsBundle {
  _generated?: boolean
  generated_at?: string | null
  spec: {
    system: { name: string; version: string; type?: string }
    identity?: { mission?: string; not?: string[] }
    cognitive_loop: string[]
    principles: { id: string; title: string; status: string; summary?: string }[]
    core_modules: { id: string; title: string }[]
    universes?: { id: string; title: string }[]
    memory?: { id: string; title: string }[]
    intervention_levels?: string[]
    permissions?: Record<string, string>
    ui?: { philosophy?: string; primary_concept?: string }
  }
  state: {
    last_updated: string
    spec_version: string
    phase: string
    label?: string
    systems: Record<string, { status: DocStatus; note?: string }>
    universes: Record<string, { status: DocStatus; note?: string } | string>
    ui?: { status?: string; data_mode?: string; routes?: string[] }
    models?: { status?: string; architecture?: string; providers?: string[] }
    working: string[]
    partial: string[]
    mock: string[]
    broken: string[]
    not_implemented: string[]
    next_priorities: string[]
  }
  decisions:
    | {
        id: string
        title: string
        status: string
        date?: string
        spec_version?: string
        context?: string
        decision: string
        reason?: string
        consequences?: string[] | string
        area?: string
      }[]
    | {
        decisions: {
          id: string
          title: string
          status: string
          date?: string
          spec_version?: string
          context?: string
          decision: string
          reason?: string
          consequences?: string[] | string
          area?: string
        }[]
      }
  log: LogEntry[]
  log_counts: Record<string, number>
  lessons: { text: string; task_id?: string; result?: string; timestamp?: string; area?: string }[]
  content: Record<string, string>
  handbook?: HandbookBundle
  diagrams: Record<string, unknown>
  /** DEV-DOCS-PORTAL-001: where each canonical file and its sections start (repo-relative). */
  sources?: Record<string, SourceRef & { headings: { title: string; line: number }[] }>
  packages: {
    python: {
      name: string
      constraint?: string
      version?: string
      ecosystem: string
      section?: string
      kind?: string
      purpose?: string
    }[]
    npm: {
      name: string
      version?: string
      ecosystem: string
      section?: string
      kind?: string
      purpose?: string
    }[]
  }
}

/** A repo-relative file and a 1-based line in it. */
export interface SourceRef {
  source_path: string
  line: number
}

export interface HandbookBundle {
  title?: string | null
  locale?: string | null
  landing?: string | null
  sections: {
    id?: string
    title?: string
    pages: { id: string; title: string; path: string }[]
  }[]
  pages: Record<
    string,
    {
      id: string
      title: string
      path: string
      section_id?: string
      body: string
      missing?: boolean
      source_path?: string
      line?: number
      headings?: { title: string; level: number; line: number }[]
    }
  >
}

export interface LogEntry {
  timestamp: string
  task_id: string
  agent?: string | null
  model?: string | null
  objective: string
  starting_state?: string
  changes?: unknown[]
  // Older entries record verification as a list of steps, newer ones as a
  // single prose sentence. DevelopmentView normalises both on read.
  verification?: unknown[] | string
  result: 'SUCCESS' | 'PARTIAL' | 'FAILED' | 'ROLLED_BACK' | string
  successes?: unknown[]
  failures?: unknown[]
  lessons?: unknown[]
  technical_debt?: unknown[]
  next_action?: string
  spec_impact?: string
}
