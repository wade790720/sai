import { useId } from 'react'
import { UploadCloud, BrainCircuit, ShieldCheck, Library, Search, RefreshCw, MessagesSquare, Lightbulb, Scale, UserCheck, ArrowDown, type LucideIcon } from 'lucide-react'
import type { FlowKind } from './flowModel'
import './sai-flow.css'

export function SaiFlow({ kind, english }: { kind: FlowKind; english: boolean }) {
  const id = useId()
  const library = kind === 'library'
  const pick = (zh: string, en: string) => english ? en : zh
  const stages: { icon: LucideIcon; title: string; detail: string; boundary?: boolean }[] = library ? [
    { icon: UploadCloud, title: pick('使用者匯入文件', 'Import your documents'), detail: 'PDF / HTML / Collection' },
    { icon: BrainCircuit, title: pick('Sai 自主理解、分類、建立關聯', 'Sai understands, classifies and connects'), detail: '02 Understand + 03 Classify + 04 Connect' },
    { icon: ShieldCheck, title: pick('資訊治理與授權檢查', 'Information governance and consent'), detail: pick('05 Govern — 貫穿整個流程', '05 Govern — across the entire flow'), boundary: true },
    { icon: Library, title: pick('產生整理好的智慧圖書館', 'An organized intelligent library'), detail: pick('架位、文件、主題、證據與知識關聯', 'Shelves, documents, topics, evidence and knowledge links') },
  ] : [
    { icon: MessagesSquare, title: pick('長期對話與真實回饋', 'Long-term interaction and real feedback'), detail: pick('表達、選擇、否定、修正、經歷', 'Statements, choices, objections, corrections and experience') },
    { icon: Lightbulb, title: pick('觀察證據 → 個人理解與假說', 'Evidence → personal understanding and hypotheses'), detail: pick('來源、日期、情境 → 有條件的行為規律', 'Source, date and context → conditional patterns') },
    { icon: Scale, title: pick('支持證據、反例與不確定性', 'Evidence, counterexamples and uncertainty'), detail: pick('檢驗預測、比較替代解釋，不以重複引用當作確認', 'Test predictions and alternatives; repetition is not confirmation'), boundary: true },
    { icon: UserCheck, title: pick('本人明確確認 → 記憶形成', 'Explicit human decision → memory formation'), detail: pick('觀察 ≠ 推論 ≠ 已確認；沉默不是確認', 'Observed ≠ inferred ≠ confirmed; silence is not confirmation') },
  ]
  const abilities = library ? [
    { icon: Search, title: 'Retrieve', detail: pick('隨時搜尋與利用', 'Find and reuse at any time') },
    { icon: RefreshCw, title: 'Maintain', detail: pick('持續更新與維護', 'Keep reviewing and maintaining') },
  ] : [
    { icon: Search, title: pick('可追溯記憶', 'Traceable memory'), detail: pick('保留證據、適用情境與修正歷史', 'Retain evidence, context and revision history') },
    { icon: RefreshCw, title: pick('動態更新', 'Dynamic revision'), detail: pick('新證據 → 修正假說 → 再觀察', 'New evidence → revise → observe again') },
  ]
  return <figure className="sai-flow" aria-labelledby={`${id}-title`}>
    <figcaption id={`${id}-title`}>{library ? pick('Sai 的整合式流程', 'Sai’s integrated flow') : pick('從長期互動到可修正的記憶', 'From long-term interaction to revisable memory')}</figcaption>
    <ol className="sai-flow__stages">{stages.map(({icon: Icon, title, detail, boundary}, index) => <li key={title}>
      {index > 0 && <ArrowDown className="sai-flow__arrow" size={16} aria-hidden="true" />}
      <div className={`sai-flow__stage${boundary ? ' is-boundary' : ''}`}>
        <Icon size={21} strokeWidth={1.6} aria-hidden="true" /><strong>{title}</strong><span>{detail}</span>
      </div>
    </li>)}</ol>
    <div className="sai-flow__continuing">{abilities.map(({icon: Icon,title,detail}) => <div key={title}><Icon size={20} strokeWidth={1.6} aria-hidden="true" /><strong>{title}</strong><span>{detail}</span></div>)}</div>
    <p className="sai-flow__note">{pick('概念模型・治理橫跨各階段，底部能力持續作用；不表示完整自動化已完成。', 'Conceptual model · governance spans stages and the abilities below continue throughout; complete automation is not implied.')}</p>
  </figure>
}
