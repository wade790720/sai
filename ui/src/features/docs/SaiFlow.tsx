import { useId } from 'react'
import { UploadCloud, BrainCircuit, ShieldCheck, Library, Search, RefreshCw, MessagesSquare, Lightbulb, UserCheck, ArrowDown, type LucideIcon } from 'lucide-react'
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
    { icon: Search, title: pick('Evidence Layer｜證據層', 'Evidence Layer'), detail: pick('記錄來源、日期、情境、原始內容', 'Record sources, dates, context and original content'), boundary: true },
    { icon: Lightbulb, title: pick('Inference Layer｜推論層', 'Inference Layer'), detail: pick('價值觀、心理模型、情境反應、矛盾', 'Values, mental models, contextual responses and contradictions'), boundary: true },
    { icon: BrainCircuit, title: pick('Prediction Layer｜預測層', 'Prediction Layer'), detail: pick('在新情境中可能如何選擇、理由為何', 'How the person may choose in a new situation, and why'), boundary: true },
    { icon: UserCheck, title: pick('Validation Layer｜驗證層', 'Validation Layer'), detail: pick('本人確認、實際行為、反例、模型更新', 'Explicit confirmation, actual behaviour, counterexamples and model updates'), boundary: true },
  ]
  const abilities = library ? [
    { icon: Search, title: 'Retrieve', detail: pick('隨時搜尋與利用', 'Find and reuse at any time') },
    { icon: RefreshCw, title: 'Maintain', detail: pick('持續更新與維護', 'Keep reviewing and maintaining') },
  ] : []
  return <figure className={`sai-flow${library ? '' : ' sai-flow--memory'}`} aria-labelledby={`${id}-title`}>
    <figcaption id={`${id}-title`}>{library ? pick('Sai 的整合式流程', 'Sai’s integrated flow') : pick('Personal Understanding Engine｜個人理解引擎', 'Personal Understanding Engine')}</figcaption>
    <ol className="sai-flow__stages">{stages.map(({icon: Icon, title, detail, boundary}, index) => <li key={title}>
      {index > 0 && <ArrowDown className="sai-flow__arrow" size={16} aria-hidden="true" />}
      <div className={`sai-flow__stage${boundary ? ' is-boundary' : ''}`}>
        {library && <Icon size={21} strokeWidth={1.6} aria-hidden="true" />}<strong>{title}</strong><span>{detail}</span>
      </div>
    </li>)}</ol>
    {library ? <div className="sai-flow__continuing">{abilities.map(({icon: Icon,title,detail}) => <div key={title}><Icon size={20} strokeWidth={1.6} aria-hidden="true" /><strong>{title}</strong><span>{detail}</span></div>)}</div> : <p className="sai-flow__feedback"><RefreshCw size={16} aria-hidden="true" />{pick('持續回饋到證據與推論層', 'Continuous feedback to the Evidence and Inference layers')}</p>}
    {!library && <p className="sai-flow__principle">{pick('每一項人格或價值觀推論，都不應該只有一句摘要，而要有自己的證據鏈。', 'Every personality or value inference needs its own evidence chain, not just a summary.')}</p>}
    <p className="sai-flow__note">{library ? pick('概念模型・治理橫跨各階段，底部能力持續作用；不表示完整自動化已完成。', 'Conceptual model · governance spans stages and the abilities below continue throughout; complete automation is not implied.') : pick('概念模型・長期互動轉換成可驗證的個人模型；不表示所有層次已完整實作。', 'Conceptual model · turn long-term interaction into a testable personal model; not every layer is fully implemented.')}</p>
  </figure>
}
