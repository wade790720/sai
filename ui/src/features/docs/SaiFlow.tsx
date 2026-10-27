import { useId } from 'react'
import { flowStages, type FlowKind } from './flowModel'
import './sai-flow.css'

/** A semantic diagram: four stages, a cross-stage boundary and continuing capabilities. */
export function SaiFlow({ kind, english }: { kind: FlowKind; english: boolean }) {
  const id = useId()
  const library = kind === 'library'
  const title = library ? (english ? 'An integrated source lifecycle' : '整合式來源生命週期') : (english ? 'Evidence-grounded personal understanding' : '以證據為基礎的個人理解')
  const governance = library ? (english ? 'Govern · consent, provenance and trust at every stage' : 'Govern 治理・授權、出處與信任橫跨所有階段') : (english ? 'Uncertainty · context, alternatives and human control' : '不確定性・情境、替代解釋與本人掌控')
  return <figure className="sai-flow" aria-labelledby={`${id}-title`}>
    <figcaption id={`${id}-title`}>{title}</figcaption>
    <p className="sai-flow__boundary">{governance}</p>
    <div className="sai-flow__universe">
      <svg className="sai-flow__orbits" viewBox="0 0 700 480" aria-hidden="true">
        <defs><marker id={`${id}-arrow`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5L0 10" fill="#b8a8ed" stroke="none" /></marker></defs>
        <ellipse cx="350" cy="240" rx="310" ry="210" /><ellipse cx="350" cy="240" rx="215" ry="145" />
        {['M180 105 Q350 5 520 105', 'M570 160 Q670 240 570 325', 'M520 380 Q350 480 180 380', 'M130 325 Q30 240 130 160'].map(d => <path key={d} d={d} markerEnd={`url(#${id}-arrow)`} />)}
        <path className="sai-flow__spokes" d="M200 130L350 240L500 130 M200 350L350 240L500 350" />
        <circle cx="350" cy="240" r="76" /><circle cx="350" cy="240" r="93" />
      </svg>
      <div className="sai-flow__core"><strong>{library ? (english ? 'Library' : '圖書館') : (english ? 'Understanding' : '個人理解')}</strong><span>{english ? 'Traceable · revisable' : '可追溯・可修正'}</span></div>
      <ol className="sai-flow__stages">{flowStages[kind].map(([en, zh, enDetail, zhDetail], index) => <li key={en}>
        <span className="sai-flow__number">{index + 1}</span><div><strong>{english ? en : zh}</strong><span>{english ? enDetail : `${en}・${zhDetail}`}</span></div>
      </li>)}</ol>
    </div>
    <div className="sai-flow__continuing"><p><strong>{library ? 'Retrieve' : (english ? 'Memory formation' : '記憶形成')}</strong><span>{library ? (english ? 'Find and reuse at any time' : '隨時搜尋與再利用') : (english ? 'Observed ≠ inferred ≠ confirmed' : '觀察 ≠ 推論 ≠ 已確認')}</span></p><p><strong>{library ? 'Maintain' : (english ? 'Dynamic revision' : '動態更新')}</strong><span>{library ? (english ? 'Review, refresh, repair' : '持續檢查、更新與修復') : (english ? 'New evidence → revise → observe again' : '新證據 → 修正 → 再觀察')}</span></p></div>
    <p className="sai-flow__note">{english ? 'Conceptual model · not runtime progress or a claim of complete automation.' : '概念模型・不是即時執行進度，也不表示完整自動化已完成。'}</p>
  </figure>
}
