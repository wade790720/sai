import type { ChangeRow, WeeklyEvidence, WeeklyReview } from '../../lib/runtimeApi'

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
      personal: e.personal,
    }]
  })
}

type Translate = (key: string, options?: Record<string, unknown>) => string

/** The weekly review's placements: what Sai put in an existing region this week (移出 detaches it), then the new
 *  regions Sai suggests, one group per name, where one accept places every source of the group. */
export function weekPlacementsHTML(d: Pick<WeeklyReview, 'placed' | 'new_regions'>, T: Translate, esc: (s: string) => string): string {
  const placed = d.placed ?? []
  const groups = d.new_regions ?? []
  const placedHTML = placed.length
    ? `<h3 class="sh">${T('wk.placed')}</h3><ul class="srcs">${placed.map((p) => `<li data-testid="wk-placed" data-source-id="${esc(p.source_id)}"><b>${esc(p.title)}</b>${esc(T('wk.placedIn', { region: p.region_name }))}<button class="d-btn d-btn-secondary" data-pdet="${esc(p.placement_id)}">${T('wk.moveOut')}</button></li>`).join('')}</ul>`
    : ''
  const groupsHTML = groups.length
    ? `<h3 class="sh">${T('wk.newRegions')}</h3><ul class="srcs">${groups.map((g) => `<li data-testid="wk-new-region" data-name="${esc(g.name)}"><b>${esc(g.name)}</b>${esc(T('wk.groupSources', { count: g.sources.length, titles: g.sources.map((s) => s.title).join('、') }))}<button class="d-btn d-btn-primary" data-gacc="${esc(g.name)}">${T('wk.openRegion')}</button></li>`).join('')}</ul>`
    : ''
  return placedHTML + groupsHTML
}
