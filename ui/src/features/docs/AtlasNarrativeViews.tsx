import { Fragment, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowDown, CornerUpLeft, MessagesSquare, ShieldCheck } from 'lucide-react'
import { libraryDesign, libraryStages, understandingLayers } from './atlasData'
import { lensLabels, libraryTicketThemes, roadmapPriorities, reviewChoices } from './atlasNarrative'
import { localText, processLens, roadmapCapabilityHref, roadmapNodes, type LocalText } from './atlasModel'
import { useDocsHref } from './docsLinks'
import type { DocsBundle } from './types'
import { isRoadmapV2 } from '../dev-docs/roadmapMap'

type Lens='current'|'design'|'future'|'unrecorded'
export function AtlasNumberCard({number,title,tone='design',label,body,children}:{number:number;title:string;tone?:Lens;label?:string;body:ReactNode;children?:ReactNode}) {
 return <article className={`atlas-number-card atlas-tone-${tone}`}><span className="atlas-step">{String(number).padStart(2,'0')}</span><div><div className="atlas-row"><h3>{title}</h3>{label&&<span className="atlas-process-badge"><i aria-hidden/>{label}</span>}</div><div className="atlas-number-body">{body}</div>{children}</div></article>
}
export function AtlasStrip({tone,label,children}:{tone:Lens;label:string;children:ReactNode}) {return <div className={`atlas-strip is-${tone}`}><span>{label}</span><div>{children}</div></div>}
const title=(tag:string,text:string)=><div className="atlas-heading"><span>{tag}</span><h2>{text}</h2></div>
type Props={bundle:DocsBundle;english:boolean;evidence:(ids:string[])=>ReactNode}
function decisionStatus(bundle:DocsBundle,id:string) {const all=Array.isArray(bundle.decisions)?bundle.decisions:bundle.decisions.decisions;return all.find(d=>d.id===id)?.status??'unrecorded'}

export function AtlasUnderstanding({bundle,english,evidence}:Props) {
 const txt=(t:LocalText)=>localText(t,english);const pick=(zh:string,en:string)=>english?en:zh;const href=useDocsHref()
 return <div className="atlas-view atlas-understanding" data-atlas-view="understanding">
  {title('PERSONAL UNDERSTANDING',pick('四層責任，一條可追溯的理解過程','Four responsibilities in one traceable understanding process'))}
  <div className="atlas-card atlas-card-title"><MessagesSquare size={18} aria-hidden/>{pick('長期對話、真實選擇與回饋','Long-term conversations, real choices and feedback')}</div>
  <div className="atlas-connector"><ArrowDown size={17} aria-hidden/></div>
  <div className="atlas-layers">{understandingLayers.map((s,i)=>{const lens=processLens(bundle,[s.capability],s.intent);return <Fragment key={s.name}>{i>0&&<div className="atlas-connector"><ArrowDown size={17} aria-hidden/></div>}<AtlasNumberCard number={i+1} title={txt(s.title)} tone={lens} label={txt(lensLabels[lens])} body={txt(s.text)}><p className="atlas-detail-text">{txt(s.detail)}{s.decision&&<> <Link to={href('/docs/decisions')}>{s.decision} · {decisionStatus(bundle,s.decision)}</Link></>}</p></AtlasNumberCard></Fragment>})}</div>
  <div className="atlas-strip is-design atlas-return-note"><div className="atlas-card-title"><CornerUpLeft size={16} aria-hidden/><strong>{pick('驗證結果回饋 Evidence 與 Inference','Validation feeds Evidence and Inference')}</strong></div><p>{pick('保留反例、替代解釋、先前理解與修正理由；不把四層強制變成四個 store。','Retain counterexamples, alternative explanations, prior understanding and revision reasons; four responsibilities do not require four stores.')}</p></div>
  {title('FEEDBACK / '+pick('先用低負擔訊號','Start with low-burden signals'),pick('先分清楚訊號在回答什麼','Distinguish what each signal answers'))}
  <div className="atlas-grid atlas-three-col">{[
   [pick('想起後用上了','Recalled and used'),pick('衡量喚回的相關性與用途。','Measure recall relevance and utility.')],
   [pick('回答有幫助','The answer helped'),pick('衡量主觀效用，不直接證明主張為真。','Measure subjective utility, not whether a claim is true.')],
   [pick('本人更正','Owner correction'),pick('修訂本人陳述；不自動證明外部因果。','Revise personal statements without automatically establishing external causality.')],
  ].map(([a,b])=><div className="atlas-card" key={a}><strong>{a}</strong><p>{b}</p></div>)}</div>
  <div className="atlas-note">{pick('保存訊號類型、對象、來源、情境與時間，再判斷能更新什麼。支持/反例次數是證據摘要，需檢查獨立性，不能直接當通用 confidence。','Keep signal type, target, source, context and time before deciding what it may update. Support/counterexample counts summarize evidence, require independence checks and are never universal confidence.')}</div>
  <div className="atlas-grid atlas-three-col">{[
   [pick('解釋','Explanation'),pick('能否說明已觀察的現象？','Can it explain observed phenomena?')],
   [pick('預測','Prediction'),pick('能否在新情境事前留下可檢驗預期？','Can it freeze testable expectations before a new situation?')],
   [pick('因果支持','Causal support'),pick('是否足以支持方法造成結果？','Is there enough support that the method caused the outcome?')],
  ].map(([a,b])=><div className="atlas-card" key={a}><strong>{a}</strong><p>{b}</p></div>)}</div>
  <div className="atlas-note">{pick('不產生 confidence 分數。','No confidence score is produced.')}</div>
  <details><summary>{pick('與 Memory 學習鏈的關係','Relationship to the Memory learning chain')}</summary><p>Outcome → {pick('可信 History','trusted History')} → CASE → {pick('候選 PATTERN/PROCEDURE','PATTERN / PROCEDURE candidates')} → {pick('人確認 → 有界回想','human confirmation → bounded recall')}</p><p>{pick('可以共用審查元件與證據引用；PROCEDURE 是做法/步驟，不等於確認後的 PATTERN。個人陳述、經驗觀察與區域提案的生命週期仍需分開定義。','Review components and evidence references can be shared. PROCEDURE is a method or steps, not a confirmed PATTERN. Personal statements, experience observations and region proposals retain separate lifecycles.')}</p></details>
  <div className="atlas-links"><Link to={href('/docs/handbook/architecture-atlas#atlas.self')}>Self {pick('架構','architecture')}</Link><Link to={href('/docs/handbook/architecture-atlas#atlas.memory')}>Memory {pick('架構','architecture')}</Link></div>
  <details className="atlas-evidence-disclosure"><summary>{pick('相關能力、進度與證據','Related capabilities, progress and evidence')}</summary>{evidence(understandingLayers.map(s=>s.capability))}</details>
 </div>
}

const libraryFoundations:LocalText[]=[['原件、出處、分段、修訂沿革與 PDF 引用錨點。','Originals, provenance, segments, revision lineage and PDF citation anchors.'],['分段萃取、有界 Essence、敘事摘要與引文標記。','Segment extraction, bounded Essence, narrative summaries and quote markers.'],['歸屬、穩定編號、改名/移到區域與整理提案。','Placements, stable identifiers, rename / moving to a region and organization proposals.'],['候選關係、Domain placement 與有限衝突檢查。','Candidate relations, Domain placement and bounded conflict checks.'],['Workspace、activation、確認、consent 與 Archive grant。','Workspace scope, activation, confirmation, consent and Archive grants.'],['詞彙、別名、查詢改寫及有界檢索。','Lexical search, aliases, query rewriting and bounded retrieval.'],['來源 hash、成員與管線版本的過時提示。','Staleness signals from source hashes, members and pipeline versions.']]
export function AtlasLibrary({bundle,english,evidence}:Props) {
 const txt=(t:LocalText)=>localText(t,english);const pick=(zh:string,en:string)=>english?en:zh;const href=useDocsHref();const nodes=roadmapNodes(bundle)
 return <div className="atlas-view" data-atlas-view="library">
  {title('LIBRARY / '+pick('保留七環節的完整目標','Keep the complete seven-stage goal'),pick('以量測決定方法，以分期降低負擔','Choose methods through measurement; phase work to reduce burden'))}
  <div className="atlas-band atlas-card-title"><ShieldCheck size={18} aria-hidden/>{pick('Govern 貫穿全程；Retrieve 與 Maintain 持續作用。','Govern spans the flow; Retrieve and Maintain operate continuously.')}</div>
  <div className="atlas-stage-list">{libraryStages.map((s,i)=><details key={s.name} className="atlas-stage" open={i===0||undefined}><summary>{String(i+1).padStart(2,'0')} / {s.name}</summary><div className="atlas-strips"><AtlasStrip tone={processLens(bundle,[s.capability],'foundation')} label={pick('現有支點（局部；不等於整段品質驗收）','Partial foundations, not whole-stage quality acceptance')}>{txt(libraryFoundations[i])}</AtlasStrip><AtlasStrip tone="future" label={pick('完整目標/深化方向','Full goal / further development')}>{txt(libraryDesign[i].goal)}</AtlasStrip><AtlasStrip tone="design" label={pick('近期實作建議','Near-term implementation advice')}>{txt(libraryDesign[i].approach)}</AtlasStrip></div><details className="atlas-evidence-disclosure"><summary>{pick('此環節的正式能力與證據','Canonical capabilities and evidence for this stage')}</summary>{evidence([s.capability])}</details></details>)}</div>
  {title('DERIVED DATA / '+pick('保存與重建的邊界','Retention and reconstruction boundaries'),pick('自動升格為紀錄，保留版本歷史','Promote artifacts to records automatically; retain version history'))}
  <div className="atlas-grid atlas-two-col"><div className="atlas-card"><h3>{pick('可重建的計算結果','Reconstructible computation results')}</h3><p>{pick('未符合升格條件的衍生物皆為快取；記錄輸入、來源版本、成員、問題、語言與管線版本。過時就重算，外送仍需有效授權與預算。','Artifacts not meeting promotion criteria are caches; record inputs, source versions, members, question, language and pipeline version. Recompute stale results only with valid egress authorization and budget.')}</p></div><div className="atlas-card"><h3>{pick('自動升格的三種情況','Three automatic promotion events')}</h3><p>{pick('被引用進一則本人保留的回答；被本人手改；被本人接受的整理提案所依據。其餘都是快取，過時就重算。紀錄只增版本，不覆蓋；不加新按鈕。此為設計方向，非維護閉環已實作。','Citation in an Owner-retained answer, an Owner edit, or use as the basis of an accepted organization proposal. Other artifacts are caches. Records gain versions without overwriting, with no new button. This is design intent, not an implemented maintenance loop.')}</p></div></div>
  <div className="atlas-note">{pick('不必先建獨立依賴圖服務，仍需保留「衍生自哪些版本」的依賴資料。衍生物升格為紀錄後數量會增；JSONL 是否換 SQLite，在 LIB-IDEAL-008 開工前審，不等 v3.5。','An independent dependency-graph service is not a prerequisite, but retain the versions each artifact derives from. Promotion increases record counts; review JSONL versus SQLite before LIB-IDEAL-008 begins rather than waiting for v3.5.')}</div>
  <details><summary>{pick('LIB-IDEAL 工單與正式映射','LIB-IDEAL tickets and canonical mappings')}</summary><div className="atlas-ticket-list">{libraryTicketThemes.map((theme,i)=>{const id=`LIB-IDEAL-${String(i+1).padStart(3,'0')}`;const related=nodes.filter(n=>n.tickets?.some(t=>(typeof t==='string'?t:t.id)===id));return <div key={id}><strong>{id}</strong><p>{txt(theme)}</p>{related.length?related.map(n=><Link key={n.id} to={href(roadmapCapabilityHref(n.id))}>{n.id}</Link>):<small>{pick('canonical Roadmap 尚未列出此票連結；不推定 Notion 狀態。','Canonical Roadmap has no link for this ticket; Notion status is not inferred.')}</small>}</div>})}</div><p>{pick('保留十張工單的目標，不複製桌面 V3 的歷史進度或排期；正式能力與實作、工程驗證、產品驗收分開。','Retain all ten ticket goals without copying V3\'s historical progress or scheduling. Separate canonical capabilities, implementation, engineering checks and product acceptance.')}</p></details>
 </div>
}

export function AtlasRoadmap({bundle,english,evidence,goal}:{bundle:DocsBundle;english:boolean;evidence:(ids:string[])=>ReactNode;goal:(id:string,proves?:string,criterion?:string)=>ReactNode}) {
 const pick=(zh:string,en:string)=>english?en:zh;const href=useDocsHref();const roadmap=isRoadmapV2(bundle.roadmap)?bundle.roadmap:undefined
 return <div className="atlas-view" data-atlas-view="roadmap">{title('ROADMAP / '+pick('既有版本目標+落地建議','Existing version goals and implementation advice'),pick('先證明一段有用，再向完整願景延伸','Prove one useful segment, then extend toward the full vision'))}<div className="atlas-note">{pick('正式版本目標引用 Roadmap；紫色是建議優先驗證的取捨，不新增已核准工作。圖版 V3 不等於 Sai 產品版本。','Version goals come from Roadmap; purple highlights priorities to evaluate, not newly approved work. Diagram V3 is not a Sai product version.')}</div><div className="atlas-links"><Link to={href('/docs/roadmap')}>{pick('開啟完整 Roadmap','Open full Roadmap')}</Link></div><div className="atlas-phases">{roadmap?.horizons?.map(h=><section className="atlas-phase" key={h.id}><div className="atlas-row"><h3>{english?h.id:h.title}</h3><span className="atlas-tag is-future">{pick('既有版本目標','Existing version goal')}</span></div>{goal(h.id,h.proves,h.criterion)}{roadmapPriorities[h.id]&&<AtlasStrip tone="design" label={pick('建議優先驗證','Suggested evaluation priority')}>{localText(roadmapPriorities[h.id],english)}</AtlasStrip>}<details className="atlas-evidence-disclosure"><summary>{pick('版本能力、進度與驗收','Version capabilities, progress and acceptance')}</summary>{evidence(roadmap.nodes.filter(n=>n.horizon===h.id).map(n=>n.id))}</details></section>)}</div><details><summary>{pick('評測與成本：每階段共同通過的關卡','Evaluation and cost gates for every stage')}</summary><div className="atlas-number-list">{[
 [pick('先建立基準','Establish a baseline first'),pick('資料集、人工評分規則、失敗案例與對照方法。','Datasets, human scoring rules, failure cases and comparison methods.')],
 [pick('再做有上限的真模型量測','Then run capped real-model evaluation'),pick('需要明確授權；單次、重試、重算與月累計成本可追溯。','Explicit authorization is required; trace single-call, retry, recomputation and monthly aggregate costs.')],
 [pick('達到門檻後擴張','Expand after reaching the gates'),pick('比較品質、延遲、成本與失敗率；評估 Owner 實際使用成果。','Compare quality, latency, cost and failure rate; evaluate actual Owner outcomes.')],
 ].map(([a,b],i)=><AtlasNumberCard key={a} number={i+1} title={a} body={b}/>)}</div><p>{pick('共用用量帳本可按功能歸戶；不必為每個功能另建一份互不相通的成本資料庫。','A shared usage ledger can attribute costs by feature without separate disconnected cost databases.')}</p></details></div>
}

export function AtlasDesignChoices({bundle,english,evidence,legacy}:{bundle:DocsBundle;english:boolean;evidence:(ids:string[])=>ReactNode;legacy:ReactNode}) {
 const txt=(t:LocalText)=>localText(t,english);const pick=(zh:string,en:string)=>english?en:zh;const href=useDocsHref()
 const openIssues=[
  {label:pick('設計方向；欄位待工單','Design intent; fields await tickets'),text:pick('Task 是 Personal Context 的物件；PROJECT 可選；對話串以 id 連結。','Task belongs to Personal Context; PROJECT is optional, and threads link by id.')},
  {label:`ADR-084 · ${decisionStatus(bundle,'ADR-084')}`,text:pick('一份假說共用契約、一個審查畫面、各類各自儲存；設計 accepted 不代表實作或產品已驗收。','One hypothesis contract, one review surface and per-kind stores; accepted design does not establish implementation or product acceptance.')},
  {label:`ADR-085 · ${decisionStatus(bundle,'ADR-085')}`,text:pick('共同必填授權欄位加用途 profile；Research、Archive 與 growth 的欄位對照及相容性測試仍需逐一完成。','Shared required grant fields plus purpose profiles; Research, Archive and growth still require individual field mappings and compatibility tests.')},
  {label:pick('設計方向；實作依能力驗證','Design intent; verify implementation per capability'),text:pick('三種自動升格條件；其餘為快取，紀錄只增版本、不覆蓋。','Three automatic promotion criteria; other artifacts are caches, and records gain versions without overwriting.')},
  {label:pick('不寫死','Kept open'),text:pick('保存訊號類型、對象、來源、情境與時間，再判斷能更新什麼。回饋如何連結到假說、何時更新哪種判斷，保留開放。','Keep signal type, target, source, context and time before deciding what may update. How feedback links to hypotheses and when judgments change remains open.')},
 ]
 return <div className="atlas-view" data-atlas-view="decisions">{title('V3 / '+pick('審閱後的設計取捨','Design choices after review'),pick('保留願景深度，採用工程節制','Retain depth of vision with engineering restraint'))}<div className="atlas-number-list">{reviewChoices.map((s,i)=><AtlasNumberCard key={s.title[0]} number={i+1} title={txt(s.title)} label={pick('設計取捨','Design choice')} body={txt(s.text)}/>)}</div><details><summary>{pick('設計定案與保留開放的議題','Design decisions and issues kept open')}</summary><div className="atlas-number-list">{openIssues.map(s=><div className="atlas-card" key={s.label}><span className="atlas-tag atlas-design-label">{s.label}</span><p>{s.text}</p></div>)}</div></details><details><summary>{pick('正式決策、能力與實作證據','Canonical decisions, capabilities and implementation evidence')}</summary><div className="atlas-decisions">{['ADR-084','ADR-085'].map(id=><div className="atlas-card" key={id}><div className="atlas-row"><strong>{id}</strong><span>{decisionStatus(bundle,id)}</span></div><Link className="atlas-inline-link" to={href('/docs/decisions')}>{pick('閱讀正式決策','Read canonical decision')}</Link></div>)}</div>{evidence(['task-continuity','hypothesis-contract','grant-primitive'])}</details>{legacy}</div>
}
