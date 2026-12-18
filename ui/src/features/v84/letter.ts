import i18n from '../../i18n'
import { runtimeLetterAnswer, type DailyLetter, type LetterEvidence, type LetterSentence } from '../../lib/runtimeApi'

const T = (key: string, vars?: Record<string, unknown>) => i18n.t(`saiWorkspace:letter.${key}`, vars ?? {}) as string

/** `loading` and `error` are states of the request; the rest is the server's answer. */
export type LetterState = 'loading' | 'error' | DailyLetter

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c)

const CHIPS: [string[], (n: number) => string][] = [
  [['source_imported'], (n) => T('read', { count: n })],
  [['summary_revised'], (n) => T('revised', { count: n })],
  [['concept_created'], (n) => T('proposed', { count: n })],
  [['concepts_merged'], (n) => T('merged', { count: n })],
  [['personal_context_changed'], (n) => T('context', { count: n })],
  [['library_restructured', 'domain_created'], (n) => T('shelves', { count: n })],
]

const importNext = () => T('importNext')

const row = (spans: string[]) => (spans.length ? `<div class="props">${spans.join('')}</div>` : '')

function storeChips(letter: DailyLetter) {
  const spans: string[] = []
  if (letter.contradictions) spans.push(`<span class="p-red"><i></i>${T('contradictions', { count: letter.contradictions })}</span>`)
  if (letter.background_jobs) spans.push(`<span><i></i>${T('jobs', { count: letter.background_jobs })}</span>`)
  return spans
}

const open = (letter: DailyLetter) => letter.questions.filter((q) => !q.context_id).length

/** True when the letter's chips already report something. 「本週動態」 uses this, not a second store. */
export function letterReportsActivity(letter: DailyLetter): boolean {
  const counted = CHIPS.some(([kinds]) => kinds.some((k) => (letter.counts[k] ?? 0) > 0))
  return counted || open(letter) > 0 || Boolean(letter.contradictions) || Boolean(letter.background_jobs)
}

function chips(letter: DailyLetter) {
  const spans = CHIPS.flatMap(([kinds, label]) => {
    const n = kinds.reduce((sum, k) => sum + (letter.counts[k] ?? 0), 0)
    return n ? [`<span><i></i>${label(n)}</span>`] : []
  })
  if (open(letter)) spans.push(`<span class="p-attn"><i></i>${T('questions', { count: open(letter) })}</span>`)
  return row([...spans, ...storeChips(letter)])
}

const sentence = (s: LetterSentence, extra = '') =>
  `<span class="s ink v84r-lsent" tabindex="0" role="button" data-refs="${s.refs.map(esc).join(' ')}"${extra}>${esc(s.text)}</span>`

/** The lines that show where a sentence came from, as escaped HTML. */
export function basisHTML(refs: string[], evidence: Record<string, LetterEvidence>, when: (iso: string) => string) {
  const rows = refs.flatMap((id) => {
    const e = evidence[id]
    if (!e) return []
    const tag = e.kind === 'context' ? T('personalContext') : T('change', { when: esc(when(e.at ?? '')) })
    return [`<li><b>${esc(e.label)}</b><span>${tag}</span></li>`]
  })
  return rows.length ? `<ul class="srcs">${rows.join('')}</ul>` : ''
}

/** What the Owner has typed but not saved, by question index. The letter's HTML is replaced on every render. */
export type LetterDrafts = ReadonlyMap<number, string>

function askHTML(q: DailyLetter['questions'][number], index: number, draft: string) {
  const head = `<p>${sentence(q)}</p><div class="v84r-basis" hidden></div>`
  if (q.context_id) return `<div class="ask done">${head}<p>${T('recorded')}</p></div>`
  return `<div class="ask">${head}<textarea class="v84r-lanswer" rows="2" maxlength="1000" aria-label="${T('answerAria')}" data-letter-draft="${index}">${esc(draft)}</textarea>`
    + `<div class="v84r-lnote" role="status"></div><button class="d-btn d-btn-primary" data-letter-answer="${index}">${T('save')}</button></div>`
}

/** Sends the answer next to `button`. Returns the updated letter, or null after showing why it was not saved. */
export async function submitAnswer(button: HTMLButtonElement, date: string): Promise<DailyLetter | null> {
  const box = button.closest('.ask')
  const say = (text: string) => {
    const note = box?.querySelector<HTMLElement>('.v84r-lnote')
    if (note) note.textContent = text
    return null
  }
  const text = box?.querySelector('textarea')?.value.trim() ?? ''
  if (!text) return say(T('writeFirst'))
  button.disabled = true
  try {
    return await runtimeLetterAnswer(date, Number(button.dataset.letterAnswer), text)
  } catch {
    button.disabled = false
    return say(T('saveFailed'))
  }
}

export function renderLetter(state: LetterState, drafts: LetterDrafts = new Map()): { props: string; html: string } {
  if (state === 'loading') return { props: '', html: `<p class="empty">${T('loading')}</p>` }
  if (state === 'error') return { props: '', html: `<p class="empty">${T('failed')}</p>` }
  const letter = state
  if (letter.status === 'empty') {
    const found = storeChips(letter)
    if (found.length) {
      const next = letter.contradictions ? T('seeContradiction') : importNext()
      return { props: row(found), html: `<p class="empty">${T('nothingToday')}</p><p class="empty">${next}</p>` }
    }
    const said = letter.since ? T('noChangeSince') : T('noChangeYet')
    return { props: '', html: `<p class="empty">${said}</p><p class="empty">${importNext()}</p>` }
  }
  if (letter.status === 'failed') {
    return {
      props: chips(letter),
      html: `<p class="empty">${T('notReady')}</p><p><button class="d-btn d-btn-secondary" data-letter-retry>${T('retry')}</button></p>`,
    }
  }
  const paragraphs = letter.paragraphs.map((p) => `<p class="para">${p.map((s) => sentence(s)).join('')}</p><div class="v84r-basis" hidden></div>`).join('')
  const insight = letter.insight
    ? `<div class="insight"><small>${T('noticed')}</small><p>${sentence(letter.insight)}</p><div class="v84r-basis" hidden></div></div>` : ''
  const lead = open(letter) ? `<p class="lead2">${T('lead', { count: open(letter) })}</p>` : ''
  const asks = letter.questions.map((q, i) => askHTML(q, i, drafts.get(i) ?? '')).join('')
  return { props: chips(letter), html: `${paragraphs}${insight}${lead}${asks}<p class="sign">— Sai</p>` }
}
