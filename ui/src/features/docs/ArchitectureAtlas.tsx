import { Fragment, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowDown, ArrowLeft, ArrowUpRight, BrainCircuit, Cpu, Hand, Layers, Library, Network, PanelsTopLeft, ShieldCheck, UserRound, Workflow } from 'lucide-react'
import { atlasSystems, journeys, libraryStages, understandingLayers, type AtlasSystem } from './atlasData'
import { acceptanceText, atlasCapabilityHref, isLegacyCapability, localText, roadmapCapabilityHref, roadmapNodes, stateEvidence, visibleCapability, type AtlasMode, type LocalText } from './atlasModel'
import { useDocsHref, useDocsSourceActions } from './docsLinks'
import type { DocsBundle } from './types'
import { isRoadmapV2, type RoadmapNode } from '../dev-docs/roadmapMap'
import './architecture-atlas.css'

const icons = [Cpu, Library, UserRound, BrainCircuit, Network, Workflow, Hand, ShieldCheck, PanelsTopLeft]
const views = [ ['overview','全貌','Overview'], ['understanding','個人理解','Understanding'], ['library','圖書館','Library'], ['journeys','運作旅程','Journeys'], ['roadmap','落地路線','Roadmap'], ['decisions','設計依據','Design basis'] ] as const
type View = typeof views[number][0]
const modes: {id:AtlasMode;label:LocalText}[] = [{id:'current',label:['現況','Current']},{id:'ideal',label:['理想','Ideal']},{id:'gaps',label:['差距','Gaps']}]
const progress: Record<string,LocalText> = {shipped:['Roadmap：已交付','Roadmap: shipped'],in_progress:['Roadmap：進行中','Roadmap: in progress'],planned:['Roadmap：已規劃','Roadmap: planned'],future:['Roadmap：未來','Roadmap: future']}
const horizonGuides: Record<string,string> = {
  v1:'A usable core loop for one person on one machine.',
  'v1.1':'Reliable daily use of the main branch.',
  'v1.5':'Turn fragments into connected knowledge and support reuse.',
  v2:'Recall the right context at the right time.',
  'v2.5':'Turn outcomes into confirmed, reusable methods.',
  v3:'Complete real work under explicit grants, with action receipts.',
  'v3.5':'Make installation and data portability practical.',
  v4:'Extend the same cognitive loop to teams and organizations.',
  later:'Deferred until there is a clear practical need.',
}
const selectionFor = (hash: string) => {
  let id = ''; try { id = decodeURIComponent(hash.slice(1)) } catch { /* malformed external anchor */ }
  if (id.startsWith('capability-')) return atlasSystems.find(s=>s.capabilities.includes(id.slice(11)))?.id
  return atlasSystems.find(s=>s.id===id)?.id
}

export function ArchitectureAtlas({bundle,english}: {bundle:DocsBundle;english:boolean}) {
  const pick=(zh:string,en:string)=>english?en:zh
  const txt=(text:LocalText)=>localText(text,english)
  const href=useDocsHref(); const sourceActions=useDocsSourceActions(); const location=useLocation(); const navigate=useNavigate()
  const [view,setView]=useState<View>('overview'); const [mode,setMode]=useState<AtlasMode>(()=>location.hash.startsWith('#capability-')?'ideal':'current')
  const selection=selectionFor(location.hash)
  const changeView=(id:View)=>{setView(id);if(location.hash)navigate(href('/docs/handbook/architecture-atlas'),{replace:true})}
  const nodes=roadmapNodes(bundle); const byId=new Map(nodes.map(n=>[n.id,n]))
  const roadmap=isRoadmapV2(bundle.roadmap)?bundle.roadmap:undefined
  const selected=atlasSystems.find(s=>s.id===selection)
  const capabilities=(ids:string[])=>ids.flatMap(id=>{const node=byId.get(id);return node&&visibleCapability(bundle,node,mode)?[node]:[]})
  const pageLink=(id:string)=> <Link key={id} to={href(`/docs/handbook/${id}`)}>{id}<ArrowUpRight size={14} aria-hidden /></Link>
  const source=(path:string)=> <span className="atlas-source" key={path}><code>{path}</code>{sourceActions?.({source_path:path,line:1})}</span>
  const jump=(system:AtlasSystem)=> <Link key={system.id} to={href(`/docs/handbook/architecture-atlas#${system.id}`)}>{system.name}<ArrowUpRight size={14} aria-hidden /></Link>
  const note=(children:ReactNode)=> <div className="atlas-note">{children}</div>
  const heading=(level:string,title:string)=> <div className="atlas-heading"><span>{level}</span><h2>{title}</h2></div>
  const horizonText=(id:string,proves?:string,criterion?:string)=>english?<><p>{horizonGuides[id]??'Inspect the canonical version goal and its mapped capabilities.'}</p><details><summary>Original canonical goal and exit criterion (Chinese)</summary>{proves&&<p lang="zh-TW">{proves}</p>}{criterion&&<p lang="zh-TW">{criterion}</p>}</details></>:<>{proves&&<p>{proves}</p>}{criterion&&<p>{criterion}</p>}</>
  const cap=(node:RoadmapNode,anchor=false)=> {
    const evidence=stateEvidence(bundle,node)
    const line=bundle.sources?.['docs/source/ROADMAP.yaml']?.headings.find(h=>h.title===node.id)?.line??1
    const legacy=isLegacyCapability(bundle,node)
    const prOnly=evidence.some(e=>/pr[_ -]only/i.test(e.status))
    const verified=evidence.some(e=>/^verified$|engineering verified/i.test(e.status))
    return <section key={node.id} id={anchor?`capability-${node.id}`:undefined} className="atlas-cap" data-capability={node.id}>
      <div className="atlas-row"><h3>{english?node.id.replaceAll('-',' '):node.title}</h3><code>{node.id}</code></div>
      <div className="atlas-tags"><span className={`atlas-tag is-${node.status}`}>{txt(progress[node.status]??[node.status,node.status])}</span>{legacy&&<span className="atlas-tag">Legacy</span>}{node.maturity&&<span className="atlas-tag">{pick('原型','Prototype')}</span>}{node.horizon&&<span className="atlas-tag">{node.horizon}</span>}</div>
      <div className="atlas-acceptance">{prOnly?'PR-only':legacy?'Legacy':node.status==='future'||node.status==='planned'?pick('設計／未來；不當成 main 已完成','Design / future; not treated as complete on main'):pick('main 實作：見下方逐項 STATE 與程式證據','Main implementation: inspect individual STATE and code evidence below')}</div>
      <div className="atlas-acceptance">{verified?pick('工程驗證：部分映射有 verified 記錄，範圍見原文','Engineering: mapped records include verified evidence; see original scope'):pick('工程驗證：未在此映射另列 verified；見原記錄','Engineering: no separate verified status in this mapping; see original records')}</div>
      <div className="atlas-acceptance">{txt(acceptanceText(node))}</div>
      <div className="atlas-links"><Link to={href(roadmapCapabilityHref(node.id))}>{pick('Roadmap 能力與進度','Roadmap capability and progress')}<ArrowUpRight size={14} aria-hidden /></Link>{sourceActions?.({source_path:'docs/source/ROADMAP.yaml',line})}</div>
      <details><summary>{pick('L4｜程式、Docs、ADR、測試與驗證記錄','L4 | Code, Docs, ADR, tests and verification records')}</summary>
        <p>{pick('以下是本分支所讀取的 canonical 快照。工程 verified 限於原記錄範圍，不推定產品驗收；PR-only 需由明確 PR 證據辨識，不能由測試通過推定已合併。','This branch reads the canonical snapshot below. Engineering verification is limited to its recorded scope, not product acceptance. PR-only requires explicit PR evidence; passing tests does not imply a merge.')}</p>
        {evidence.length?evidence.map(e=><div className="atlas-state" key={e.key}><code>{e.key}</code><span>{e.status}{e.maturity?` · ${e.maturity}`:''}</span>{e.note&&<details><summary>{pick('原始驗證與限制','Original verification and limitations')}</summary><p lang="en">{e.note}</p></details>}</div>):note(pick('此能力未提供 state_key；main 實作與工程驗證未在這個能力映射中另列。','This capability has no state_key; main implementation and engineering verification are not separately recorded in this mapping.'))}
        {source('docs/source/CURRENT_STATE.json')}
        {node.decisions?.map(id=>{const all=Array.isArray(bundle.decisions)?bundle.decisions:bundle.decisions.decisions;const adr=all.find(d=>d.id===id);return <div key={id}><Link to={href('/docs/decisions')}>{id}</Link> · {adr?.status??pick('缺少記錄','Record missing')} · <span lang="en">{adr?.title}</span></div>})}
        {node.evidence?.map(e=><div key={e} className="atlas-canonical" lang="zh-TW">{e}</div>)}
        {!!node.tickets?.length&&<div className="atlas-links" aria-label={pick('未來與關聯工單','Future and related tickets')}>{node.tickets.map(t=>typeof t==='string'?<code key={t}>{t}</code>:t.url?<a key={t.id} href={t.url} target="_blank" rel="noreferrer">{t.id}</a>:<code key={t.id}>{t.id}</code>)}</div>}
        {english&&<details><summary>Canonical Chinese wording</summary><div lang="zh-TW">{node.title}<br/>{node.why}<br/>{node.problem}</div></details>}
      </details>
    </section>
  }
  const capList=(ids:string[],anchors=false)=>{const list=capabilities(ids);return <div className="atlas-caps">{list.length?list.map(node=>cap(node,anchors)):note(pick('此視角沒有對應能力；可切換理想查看設計方向。','No mapped capabilities in this view. Switch to Ideal for design intent.'))}</div>}
  const systemDetail=(s:AtlasSystem)=> <div data-atlas-system={s.id}>
    {heading(`L2 / ${s.id}`,`${s.name} · ${txt(s.title)}`)}
    {note(pick('WHAT／HOW／WHY 描述系統責任與設計方向，不表示整個系統已完成；下方能力清單依目前視角投影實作、驗證與驗收記錄。','WHAT/HOW/WHY describe responsibilities and design intent, not completion of the whole system. The capability list below projects implementation, verification and acceptance for the selected perspective.'))}
    <dl className="atlas-explain"><dt>WHAT</dt><dd>{txt(s.what)}</dd><dt>HOW</dt><dd>{txt(s.how)}</dd><dt>WHY</dt><dd>{txt(s.why)}</dd></dl>
    <div className="atlas-links">{s.pages.map(pageLink)}</div>
    <details><summary>{pick('不變量與守護依據','Invariants and guarding evidence')}</summary>{s.guards.map(g=><div className="atlas-invariant" key={g.rule[0]}><strong>{txt(g.rule)}</strong><div>{pick('守它的測試或票','Guarding tests or tickets')}</div>{g.evidence.length?g.evidence.map(source):<span>{pick('尚無守護測試記錄','No guarding test recorded')}</span>}{g.caveat&&<p>{txt(g.caveat)}</p>}</div>)}{note(pick('測試路徑是證據入口，不代表本次重驗了所有產品行為；ADR 是設計依據。','Test paths are evidence entry points, not a claim that all product behavior was retested here; ADRs establish design intent.'))}</details>
    <details><summary>{pick('程式位置','Code locations')}</summary>{s.code.map(source)}</details>
    {heading('L4',pick('能力、進度與證據','Capabilities, progress and evidence'))}{capList(s.capabilities,true)}
  </div>
  return <section className="architecture-atlas" data-testid="architecture-atlas" lang={english?'en':'zh-TW'}>
    <div className="atlas-toolbar"><div><Layers size={18} aria-hidden/><span>SAI / ARCHITECTURE ATLAS</span></div><div className="atlas-modes" role="group" aria-label={pick('架構視角','Architecture perspective')}>{modes.map(m=><button key={m.id} type="button" aria-pressed={mode===m.id} onClick={()=>setMode(m.id)}>{txt(m.label)}</button>)}</div></div>
    {note(pick('現況預設讀取本分支 generated docs bundle 的 ROADMAP／CURRENT_STATE；理想與差距共用同一份能力。進度、工程驗證與產品驗收分開。','Current reads this branch’s generated ROADMAP/CURRENT_STATE bundle; Ideal and Gaps use the same capabilities. Progress, engineering verification and product acceptance remain distinct.'))}
    <div className="atlas-legend"><span className="is-current">{pick('綠：現有支點','Green: current foundations')}</span><span className="is-future">{pick('藍：未完成能力','Blue: unfinished capabilities')}</span><span className="is-design">{pick('紫：設計與邊界','Purple: design and boundaries')}</span></div>
    <nav className="atlas-nav" aria-label={pick('Atlas 閱讀入口','Atlas reading views')}>{views.map(([id,zh,en])=><button key={id} type="button" aria-pressed={!selected&&view===id} onClick={()=>changeView(id)}>{pick(zh,en)}</button>)}</nav>
    {selected?<><button className="atlas-back" type="button" onClick={()=>changeView('overview')}><ArrowLeft size={16} aria-hidden/>{pick('返回全貌','Back to overview')}</button>{systemDetail(selected)}</>:<>
      {view==='overview'&&<>
        {heading('L0',pick('一個長期認知夥伴','A long-term cognitive partner'))}
        <div className="atlas-grid"><div className="atlas-card">{pick('你與長期工作：問題、目標、限制、回饋。','You and ongoing work: questions, goals, constraints, feedback.')}</div><div className="atlas-card">{pick('協作入口：對話、文件、擷取、任務。','Collaboration: conversation, documents, capture, tasks.')}</div><div className="atlas-card">{pick('外部世界：來源、Provider、工具；外送受授權限制。','Outside world: sources, providers, tools; authorization bounds egress.')}</div></div>
        <div className="atlas-boundary"><h3>{pick('Workspace｜同一個人的資料基礎','Workspace | One person’s data foundation')}</h3><p>{pick('Source／Segment、Claim／Evidence、Personal Context、Outcome／CASE、PATTERN／PROCEDURE、GOAL／PROJECT、Shelf／Alias。四模型是認知責任，九系統是導航視角；不代表四份資料庫或九個服務。','Source/Segment, Claim/Evidence, Personal Context, Outcome/CASE, PATTERN/PROCEDURE, GOAL/PROJECT, Shelf/Alias. Four models describe cognitive responsibilities; nine systems provide navigation, not four databases or nine services.')}</p>
          <details><summary>{pick('四模型：同一資料基礎的不同責任','Four models: different responsibilities over one data foundation')}</summary><div className="atlas-grid">{[['Self','你是誰、如何取捨','Who you are and how you choose'],['World','目前情境與世界','Current context and world'],['Knowledge','知道什麼、依據為何','What is known and on what basis'],['Goal','往哪裡走、成功判準','Direction and success criteria']].map(([name,zh,en])=><div className="atlas-card" key={name}><strong>{name}</strong><p>{pick(zh,en)}</p></div>)}</div>{note(pick('SPEC four_models 是設計方向，World Model 沒有完整 Roadmap 能力節點；Task 連續性不取代完整 World Model。','SPEC four_models is design intent. World Model has no complete Roadmap node; Task continuity does not replace it.'))}</details>
        </div>
        <div className="atlas-runtime-boundary"><h3>{pick('Runtime｜協作、情境與推理邊界','Runtime | Collaboration, context and inference boundary')}</h3>
        {note(pick('以下是完整協作責任的概念主幹，不表示每一段已實作。Workspace 資料依範圍選入情境；送往外部模型或工具前另過授權閘門。','The following is the conceptual collaboration backbone, not a claim of full implementation. Workspace data enters context within scope; external models and tools require a separate authorization gate.'))}
        <div className="atlas-process">{[['取得與整理','Acquire and organize'],['理解情境與形成建議','Understand context and recommend'],['受治理行動','Governed action'],['結果回訪與修正','Revisit outcomes and revise']].map(([zh,en],i)=><Fragment key={en}>{i>0&&<ArrowDown className="atlas-process-arrow" size={16} aria-hidden/>}<div><span>{String(i+1).padStart(2,'0')}</span><strong>{pick(zh,en)}</strong></div></Fragment>)}</div>
        <div className="atlas-governance"><ShieldCheck size={19} aria-hidden/><div><strong>{pick('治理貫穿全程','Governance spans the entire flow')}</strong><p>{pick('Grant：允許做什麼。Checkpoint：工作進度。Receipt：實際動作與副作用。共同欄位加用途 profile，保留各入口閘門。','Grant: what is allowed. Checkpoint: work progress. Receipt: actual actions and side effects. Shared fields plus purpose profiles preserve each entry point’s gate.')}</p></div></div></div>
        <details><summary>Kernel / Workspace / Pack</summary><p>{pick('Kernel 是可重用契約；Workspace 保存個人認知；Pack 是可攜領域知識。個人資料不得成為 Kernel 邏輯。Pack 安裝、跨範圍引用與多人治理依正式規劃另行完成。','Kernel holds reusable contracts; Workspace holds personal cognition; Packs hold portable domain knowledge. Personal data never becomes Kernel logic. Pack installation, cross-scope references and multi-user governance follow the approved plan.')}</p>{capList(['kernel-workspace'])}</details>
        {heading('L1 → L2',pick('九個系統，按責任深入','Nine systems, explored by responsibility'))}
        <div className="atlas-grid">{atlasSystems.map((s,i)=>{const Icon=icons[i];return <Link className="atlas-card atlas-system" key={s.id} to={href(`/docs/handbook/architecture-atlas#${s.id}`)} data-atlas-link={s.id}><div><Icon size={21} aria-hidden/><ArrowUpRight size={16} aria-hidden/></div><strong>{s.name}</strong><span>{txt(s.title)}</span><small>{capabilities(s.capabilities).length} {pick('項對應能力','mapped capabilities')}</small></Link>})}</div>
      </>}
      {view==='understanding'&&<>{heading('L2 / Self',pick('個人理解四層','Four responsibilities of personal understanding'))}<div className="atlas-layers">{understandingLayers.map((s,i)=><div key={s.name} className="atlas-card"><span>{String(i+1).padStart(2,'0')} / {s.name}</span><p>{txt(s.text)}</p><Link className="atlas-inline-link" to={href(atlasCapabilityHref(s.capability))} onClick={()=>setMode('ideal')}>{s.capability}<ArrowUpRight size={14} aria-hidden/></Link></div>)}</div>{note(pick('Validation 回到 Evidence 與 Inference，保留假說版本、反例與修正理由。USED 衡量喚回用途，helpful 衡量主觀效用，本人更正修訂陳述；這些訊號不直接證明主張或因果。','Validation feeds Evidence and Inference, preserving versions, counterexamples and revision reasons. USED measures recall utility; helpful measures subjective utility; corrections revise statements. None directly proves a claim or causality.'))}<p>{pick('保存訊號類型、對象、來源、情境與時間，再判斷能更新什麼；不寫死更新規則。','Keep signal type, target, source, context and time, then determine what it may update; the update rule remains open.')}</p><div className="atlas-links">{jump(atlasSystems[2])}{jump(atlasSystems[3])}{pageLink('personal-context')}</div>{capList(['hypothesis-contract','prediction-ledger','epistemic-engine'])}</>}
      {view==='library'&&<>{heading('L2 / Library',pick('七環節，同一條工作主幹','Seven responsibilities in one working flow'))}{note(pick('Govern 跨層；Retrieve 與 Maintain 持續作用。以下能力是相關支點，不代表各環節理想品質全部完成。','Govern spans layers; Retrieve and Maintain continue throughout. Mapped capabilities are foundations, not proof that each ideal stage is complete.'))}{libraryStages.map((s,i)=><details key={s.name} className="atlas-stage"><summary>{String(i+1).padStart(2,'0')} / {s.name}</summary><p>{txt(s.text)}</p>{capList([s.capability])}</details>)}<div className="atlas-boundary"><h3>{pick('衍生物：快取與紀錄','Derived artifacts: caches and records')}</h3><p>{pick('三種情況自動升格為紀錄：被引用進本人保留的回答；被本人手改；被本人接受的整理提案所依據。其餘為快取，過時後在有效授權與預算內重算。紀錄只增版本、不覆蓋，不加新按鈕。此為 V3 設計決定，不宣稱維護閉環已實作。','Three events promote an artifact to a record: citation in an Owner-retained answer, an Owner edit, or use as the basis of an accepted organization proposal. Other artifacts are caches; stale ones recompute only under valid authorization and budget. Records gain versions, never silent overwrites, with no new button. This is a V3 design decision, not an implemented maintenance loop.')}</p><p>{pick('JSONL 是否換 SQLite，在 LIB-IDEAL-008 開工前審，時機可能早於 v3.5。','Review JSONL versus SQLite before LIB-IDEAL-008 begins; storage timing may precede v3.5.')}</p></div>{note(pick('工單連結與狀態只引用 canonical Roadmap，不複製桌面 V3 的歷史 Notion 狀態。未實作票不得標成已交付。','Ticket links and progress come only from the canonical Roadmap, not the desktop V3’s historical Notion snapshot. Unimplemented tickets are never labeled shipped.'))}{capList(['knowledge-library','source-alias-ui','essence-synthesis'])}</>}
      {view==='journeys'&&<>{heading('L3',pick('五條端到端運作旅程','Five end-to-end journeys'))}{journeys.map(j=><section className="atlas-journey" key={j.id} id={j.id}><h3>{txt(j.title)}</h3><ol>{j.steps.map(step=><li key={step[0]}>{txt(step)}</li>)}</ol>{note(txt(j.boundary))}<div className="atlas-links">{j.systems.map(id=>jump(atlasSystems.find(s=>s.id===id)!))}</div><details><summary>{pick('逐項查看實作與差距','Inspect implementation and gaps per capability')}</summary>{capList(j.capabilities)}</details></section>)}</>}
      {view==='roadmap'&&<>{heading('L4 / Roadmap',pick('同一能力的版本與里程碑','Versions and milestones for the same capabilities'))}<p>{pick('如何運作解釋 WHAT／HOW／WHY；Roadmap 說明進度與里程碑。兩者使用相同 capability id。','How it works explains WHAT/HOW/WHY; Roadmap explains progress and milestones. Both use the same capability ids.')}</p><div className="atlas-links"><Link to={href('/docs/roadmap')}>{pick('開啟完整 Roadmap','Open full Roadmap')}<ArrowUpRight size={14} aria-hidden/></Link>{pageLink('roadmap')}</div>{roadmap?.horizons?.map(h=><details key={h.id}><summary>{english?h.id:h.title}</summary>{horizonText(h.id,h.proves,h.criterion)}{h.id==='v3.5'&&note(pick('儲存時機可能提前；LIB-IDEAL-008 開工前另審。','Storage may move earlier; review before LIB-IDEAL-008 starts.'))}{capList(nodes.filter(n=>n.horizon===h.id).map(n=>n.id))}</details>)}</>}
      {view==='decisions'&&<>{heading('L4 / Design',pick('設計依據與未解問題','Design basis and open questions'))}<div className="atlas-decisions">{['ADR-084','ADR-085'].map(id=>{const list=Array.isArray(bundle.decisions)?bundle.decisions:bundle.decisions.decisions;const d=list.find(x=>x.id===id);return <div className="atlas-card" key={id}><div className="atlas-row"><strong>{id}</strong><span>{d?.status??pick('未記錄','Unrecorded')}</span></div><p>{id==='ADR-084'?pick('一份假說共用契約、一個審查畫面、各類各自儲存。支持與反例只作計數；預測不新增觸發。','One hypothesis contract, one review surface, per-kind stores. Support and counterexamples are counts; predictions add no trigger.'):pick('共同授權必填欄位加用途 profile；相容映射與測試屬後續工作，不由 ADR 假定已完成。','Shared required grant fields plus purpose profiles; compatibility mapping and tests are future work, not assumed by the ADR.')}</p><Link to={href('/docs/decisions')}>{pick('閱讀正式決策','Read canonical decision')}</Link></div>})}</div>{capList(['task-continuity','hypothesis-contract','grant-primitive'])}<div className="atlas-boundary"><h3>{pick('保留開放','Kept open')}</h3><p>{pick('回饋如何更新哪種判斷不寫死；Task 細部欄位留給工單；衍生物保存與儲存切換需工程驗證。本頁不新增 accepted SPEC，也不把設計 accepted 當產品已驗收。','Do not freeze how feedback updates judgments; Task fields await tickets; artifact retention and storage changes need engineering verification. This page creates no accepted SPEC and never treats accepted design as product acceptance.')}</p></div><details><summary>{pick('Legacy 與證據限制','Legacy and evidence limitations')}</summary><p>{pick('舊 canonical Scene 描述部分 Legacy 元件；Atlas 不把它改標 current，也不修改舊路由。PR-only 及產品驗收只依明確 canonical 證據；缺資料就標未另列。','Old canonical Scenes describe some Legacy components. Atlas neither relabels them current nor changes legacy routes. PR-only and product acceptance require explicit canonical evidence; missing records stay unrecorded.')}</p>{pageLink('legacy')}{source('docs/source/scenes/sai.yaml')}{source('docs/reports/ideal-atlas-review-2026-10-29.md')}</details></>}
    </>}
    <div className="atlas-footer">{pick('資料生成時間','Bundle generated')}: {bundle.generated_at??'—'} · SPEC {bundle.spec.system.version}<br/>{pick('圖版源自桌面 V3；Docs 整合為本分支工作，待 Owner 驗收。','Based on desktop V3; this branch’s Docs integration awaits Owner acceptance.')}</div>
    <div className="atlas-sr" aria-live="polite">{selected?.name??views.find(v=>v[0]===view)?.[english?2:1]} · {txt(modes.find(m=>m.id===mode)!.label)}</div>
  </section>
}
