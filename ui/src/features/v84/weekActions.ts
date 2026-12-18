import type { ChangeRow, WeeklyEvidence } from '../../lib/runtimeApi'

/** Change-log rows carried on a weekly review, shaped for the same resolver the timeline uses. */
export function weekChangeRows(evidence: readonly WeeklyEvidence[]): ChangeRow[] {
  return evidence.flatMap((e) => {
    if (e.kind !== 'change' || !e.change_kind) return []
    return [{
      id: e.id,
      at: e.at,
      kind: e.change_kind,
      subject_kind: e.subject_kind ?? '',
      subject_id: e.subject_id ?? '',
      summary: '',
      refs: e.refs ?? [],
    }]
  })
}
