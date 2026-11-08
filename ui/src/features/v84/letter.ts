import { runtimeLetterAnswer, type DailyLetter, type LetterEvidence, type LetterSentence } from '../../lib/runtimeApi'

/** `loading` and `error` are states of the request; the rest is the server's answer. */
export type LetterState = 'loading' | 'error' | DailyLetter

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c)

const CHIPS: [string[], (n: number) => string][] = [
  [['source_imported'], (n) => `讀了 ${n} 份新來源`],
  [['summary_revised'], (n) => `改了 ${n} 個理解`],
  [['concept_created'], (n) => `提出 ${n} 個概念`],
  [['concepts_merged'], (n) => `合併了 ${n} 組概念`],
  [['personal_context_changed'], (n) => `更新了 ${n} 項個人脈絡`],
  [['library_restructured', 'domain_created'], (n) => `整理了 ${n} 次書架`],
]

const IMPORT_NEXT = '匯入一份來源，明天的信就會有內容。'

const row = (spans: string[]) => (spans.length ? `<div class="props">${spans.join('')}</div>` : '')

function storeChips(letter: DailyLetter) {
  const spans: string[] = []
  if (letter.contradictions) spans.push(`<span class="p-red"><i></i>${letter.contradictions} 個矛盾</span>`)
  if (letter.background_jobs) spans.push(`<span><i></i>完成了 ${letter.background_jobs} 件背景工作</span>`)
  return spans
}

const open = (letter: DailyLetter) => letter.questions.filter((q) => !q.context_id).length

function chips(letter: DailyLetter) {
  const spans = CHIPS.flatMap(([kinds, label]) => {
    const n = kinds.reduce((sum, k) => sum + (letter.counts[k] ?? 0), 0)
    return n ? [`<span><i></i>${label(n)}</span>`] : []
  })
  if (open(letter)) spans.push(`<span class="p-attn"><i></i>${open(letter)} 個問題</span>`)
  return row([...spans, ...storeChips(letter)])
}

const sentence = (s: LetterSentence, extra = '') =>
  `<span class="s ink v84r-lsent" tabindex="0" role="button" data-refs="${s.refs.map(esc).join(' ')}"${extra}>${esc(s.text)}</span>`

/** The lines that show where a sentence came from, as escaped HTML. */
export function basisHTML(refs: string[], evidence: Record<string, LetterEvidence>, when: (iso: string) => string) {
  const rows = refs.flatMap((id) => {
    const e = evidence[id]
    if (!e) return []
    const tag = e.kind === 'context' ? '個人脈絡' : `變更 · ${esc(when(e.at ?? ''))}`
    return [`<li><b>${esc(e.label)}</b><span>${tag}</span></li>`]
  })
  return rows.length ? `<ul class="srcs">${rows.join('')}</ul>` : ''
}

/** What the Owner has typed but not saved, by question index. The letter's HTML is replaced on every render. */
export type LetterDrafts = ReadonlyMap<number, string>

function askHTML(q: DailyLetter['questions'][number], index: number, draft: string) {
  const head = `<p>${sentence(q)}</p><div class="v84r-basis" hidden></div>`
  if (q.context_id) return `<div class="ask done">${head}<p>已記成候選。到「Sai 眼中的你」確認後，Sai 才會用它。</p></div>`
  return `<div class="ask">${head}<textarea class="v84r-lanswer" rows="2" maxlength="1000" aria-label="回答這個問題" data-letter-draft="${index}">${esc(draft)}</textarea>`
    + `<div class="v84r-lnote" role="status"></div><button class="opt pri" data-letter-answer="${index}">記下來</button></div>`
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
  if (!text) return say('先寫下你的回答。')
  button.disabled = true
  try {
    return await runtimeLetterAnswer(date, Number(button.dataset.letterAnswer), text)
  } catch {
    button.disabled = false
    return say('沒有記下來。請再試一次。')
  }
}

export function renderLetter(state: LetterState, drafts: LetterDrafts = new Map()): { props: string; html: string } {
  if (state === 'loading') return { props: '', html: '<p class="empty">正在讀取信⋯</p>' }
  if (state === 'error') return { props: '', html: '<p class="empty">讀取失敗。請確認 Sai 已啟動。</p>' }
  const letter = state
  if (letter.status === 'empty') {
    const found = storeChips(letter)
    if (found.length) {
      const next = letter.contradictions ? '到圖書館的主題頁，看矛盾的兩邊。' : IMPORT_NEXT
      return { props: row(found), html: `<p class="empty">今天沒有新內容可以寫成信。</p><p class="empty">${next}</p>` }
    }
    const said = letter.since ? '上次的信之後，沒有新的變化。' : 'Sai 還沒有記到任何變化。'
    return { props: '', html: `<p class="empty">${said}</p><p class="empty">${IMPORT_NEXT}</p>` }
  }
  if (letter.status === 'failed') {
    return {
      props: chips(letter),
      html: '<p class="empty">信還沒寫好。</p><p><button class="opt" data-letter-retry>再試一次</button></p>',
    }
  }
  const paragraphs = letter.paragraphs.map((p) => `<p class="para">${p.map((s) => sentence(s)).join('')}</p><div class="v84r-basis" hidden></div>`).join('')
  const insight = letter.insight
    ? `<div class="insight"><small>我注意到</small><p>${sentence(letter.insight)}</p><div class="v84r-basis" hidden></div></div>` : ''
  const lead = open(letter) ? `<p class="lead2">想問你 ${open(letter)} 件事。</p>` : ''
  const asks = letter.questions.map((q, i) => askHTML(q, i, drafts.get(i) ?? '')).join('')
  return { props: chips(letter), html: `${paragraphs}${insight}${lead}${asks}<p class="sign">— Sai</p>` }
}
