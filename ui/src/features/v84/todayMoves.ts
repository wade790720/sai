import i18n from '../../i18n'
import type { StandingState } from '../../lib/runtimeApi'
import { autoGrowthReason } from '../sai-home/knowledge/library/autoGrowth'
import type { TimelineItem } from './timeline'
import { letterReportsActivity, type LetterState } from './letter'
import { esc } from './replica/html'

const T = (key: string, vars?: Record<string, unknown>) => i18n.t(`saiWorkspace:${key}`, vars ?? {}) as string

/**
 * Kinds whose row count equals the letter's count, and every row opens a screen or is a personal file.
 * A partial list would disagree with 「讀了 N 份」, so that kind is left out.
 */
export function rowsToShow(counts: Record<string, number>, items: readonly TimelineItem[]): TimelineItem[] {
  const byKind = new Map<string, TimelineItem[]>()
  for (const it of items) {
    const list = byKind.get(it.kind) ?? []
    list.push(it)
    byKind.set(it.kind, list)
  }
  const keep = new Set<string>()
  for (const [kind, count] of Object.entries(counts)) {
    if (!count) continue
    const list = byKind.get(kind) ?? []
    if (list.length === count && list.every((it) => it.go || it.personal)) keep.add(kind)
  }
  return items.filter((it) => keep.has(it.kind))
}

/** One change as a list row. `go` is the page it opens; a personal file opens none. */
export function moveRow(it: TimelineItem, go: string | null = it.go): string {
  const name = it.personal ? T('timeline.personalFile') : it.name ? T('timeline.named', { name: it.name }) : ''
  const text = `<b>${esc(T(`kind.${it.kind}`, { defaultValue: it.kind }) + name)}</b>`
  return go ? `<li><button type="button" class="sai-row erow" data-go="${esc(go)}">${text}</button></li>` : `<li>${text}</li>`
}

export const importFirstHTML = (): string =>
  `<p class="empty"><button type="button" class="d-link d-link-hover d-link-primary" data-go="doc:lib">${T('map.importFirst')}</button></p>`

/**
 * 「本週動態」 from the letter. `linked` is null until the same change window has been read.
 * Quiet letters say the week is empty. A letter that already counts something never says that,
 * and only lists a kind when every one of its rows opens.
 */
export function weekBlock(letter: LetterState, linked: readonly TimelineItem[] | null): string {
  if (typeof letter !== 'object') return ''
  if (!letterReportsActivity(letter)) {
    return `<h3 class="sh">${T('today.thisWeek')}</h3><p class="empty">${T('today.noWeek')}</p>`
  }
  if (!linked) return ''
  const shown = rowsToShow(letter.counts, linked)
  if (!shown.length) return ''
  const lis = shown.map((it) => moveRow(it)).join('')
  return `<h3 class="sh">${T('today.thisWeek')}</h3><ul class="srcs">${lis}</ul>`
}

/** 「自動整理已暫停」 and why, on Today. Empty while the standing grant runs or is off. Nothing here asks per item. */
export function pausedBlock(standing: StandingState | null): string {
  if (!standing?.paused) return ''
  const shell = (key: string, vars?: Record<string, unknown>) => i18n.t(`saiShell:${key}`, vars ?? {}) as string
  const why = standing.problem ? shell('autoGrowth.pausedWhy', { reason: autoGrowthReason(shell, i18n.language, standing.problem) }) : ''
  return `<p class="lerr" data-testid="today-auto-paused" data-reason="${esc(standing.problem?.reason ?? '')}">${esc(shell('autoGrowth.paused') + why)} `
    + `<a class="d-link d-link-hover d-link-primary" data-go="doc:settings">${esc(shell('autoGrowth.toSettings'))}</a></p>`
}
