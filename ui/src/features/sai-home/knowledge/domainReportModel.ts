import type { DomainReport, DomainReportSource } from '../../../lib/runtimeApi'
import type { LibraryJob } from './library/model'

/** A Library job as the runtime lists it; domain_report jobs carry their Domain in inputs. */
export type ReportJob = LibraryJob & { kind?: string; inputs?: { domain_id?: string; question?: string }; created_at?: string }

export const REPORT_PHASES = ['phase1', 'phase2', 'phase3', 'phase4', 'phase5'] as const

const DONE = new Set(['COMPLETE', 'COMPLETE_WITH_LIMITATIONS', 'SKIPPED_NO_EVIDENCE'])

/** The newest report job for this Domain, or null. */
export function latestJob(jobs: ReportJob[], domainId: string): ReportJob | null {
  const mine = jobs.filter((j) => j.kind === 'domain_report' && j.inputs?.domain_id === domainId)
  mine.sort((a, b) => (b.created_at ?? '').localeCompare(a.created_at ?? ''))
  return mine[0] ?? null
}

/** The phase a running report is in: the first one not finished. */
export function currentPhase(job: Pick<LibraryJob, 'phases'>): string {
  return REPORT_PHASES.find((p) => !phaseDone(job, p)) ?? 'phase5'
}

export function phaseDone(job: Pick<LibraryJob, 'phases'>, phase: string): boolean {
  return DONE.has(job.phases?.[phase]?.status ?? '')
}

export interface CiteDetail { source: DomainReportSource; quotes: { claim: string; quote: string; stance: 'supports' | 'challenges' }[] }

/** What a [S#] mark expands to: the source and every quote that a checked claim rests on. */
export function citeDetail(report: Pick<DomainReport, 'sources' | 'claims'>, citeId: string): CiteDetail | null {
  const source = report.sources.find((s) => s.cite_id === citeId)
  if (!source) return null
  const quotes: CiteDetail['quotes'] = []
  for (const c of report.claims) {
    for (const e of c.supporting ?? []) if (e.cite_id === citeId) quotes.push({ claim: c.text, quote: e.quote, stance: 'supports' })
    for (const e of c.challenging ?? []) if (e.cite_id === citeId) quotes.push({ claim: c.text, quote: e.quote, stance: 'challenges' })
  }
  return { source, quotes }
}

/** The link text of a citation mark the report writes as [S3](url). */
export function citeIdOf(text: string): string | null {
  const m = /^S\d+$/.exec(text.trim())
  return m ? m[0] : null
}
