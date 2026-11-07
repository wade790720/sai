import type { DailyLetter, LetterEvidence, LetterSentence } from '../../lib/runtimeApi'

/** `loading` and `error` are states of the request; the rest is the server's answer. */
export type LetterState = 'loading' | 'error' | DailyLetter

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c] ?? c)

const CHIPS: [string[], (n: number) => string][] = [
  [['source_imported'], (n) => `讀了 ${n} 份新來源`],
  [['summary_revised'], (n) => `改了 ${n} 個理解`],
  [['concept_created'], (n) => `新增 ${n} 個概念`],
  [['concepts_merged'], (n) => `合併了 ${n} 組概念`],
  [['personal_context_changed'], (n) => `更新了 ${n} 項個人脈絡`],
  [['library_restructured', 'domain_created'], (n) => `整理了 ${n} 次書架`],
]

function chips(letter: DailyLetter) {
  const spans = CHIPS.flatMap(([kinds, label]) => {
    const n = kinds.reduce((sum, k) => sum + (letter.counts[k] ?? 0), 0)
    return n ? [`<span><i></i>${label(n)}</span>`] : []
  })
  if (letter.questions.length) spans.push(`<span class="p-attn"><i></i>${letter.questions.length} 個問題</span>`)
  return spans.length ? `<div class="props">${spans.join('')}</div>` : ''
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

export function renderLetter(state: LetterState): { props: string; html: string } {
  if (state === 'loading') return { props: '', html: '<p class="empty">正在讀取信⋯</p>' }
  if (state === 'error') return { props: '', html: '<p class="empty">讀取失敗。請確認 Sai 已啟動。</p>' }
  const letter = state
  if (letter.status === 'empty') {
    const said = letter.since ? '上次的信之後，沒有新的變化。' : 'Sai 還沒有記到任何變化。'
    return { props: '', html: `<p class="empty">${said}</p><p class="empty">匯入一份來源，明天的信就會有內容。</p>` }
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
  const asks = letter.questions.length
    ? `<p class="lead2">想問你 ${letter.questions.length} 件事。</p>${letter.questions.map((q, i) =>
      `<div class="ask"><p>${sentence(q)}</p><div class="v84r-basis" hidden></div><div class="opts"><button class="opt" data-letter-ask="${i}">在對話裡回答</button></div></div>`).join('')}`
    : ''
  return { props: chips(letter), html: `${paragraphs}${insight}${asks}<p class="sign">— Sai</p>` }
}
