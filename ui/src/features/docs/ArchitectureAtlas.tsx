import { Fragment, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowDown, ArrowLeft, ArrowUpRight, BrainCircuit, CornerUpLeft, Cpu, Flag, GitCompareArrows, Globe, Hand, KeyRound, Layers, Library, MessagesSquare, Network, PanelsTopLeft, ReceiptText, Route, Save, ShieldCheck, UserRound, Workflow } from 'lucide-react'
import { atlasModelViews, atlasProcess, atlasSystems, journeys, type AtlasSystem } from './atlasData'
import { acceptanceText, isLegacyCapability, localText, processLens, roadmapCapabilityHref, roadmapNodes, stateEvidence, visibleCapability, type AtlasMode, type LocalText } from './atlasModel'
import { useDocsHref, useDocsSourceActions } from './docsLinks'
import type { DocsBundle } from './types'
import type { RoadmapNode } from '../dev-docs/roadmapMap'
import { AtlasDesignChoices, AtlasLibrary, AtlasRoadmap, AtlasStrip, AtlasUnderstanding } from './AtlasNarrativeViews'
import { lensLabels, systemNarrative } from './atlasNarrative'
import './architecture-atlas.css'

const icons = [Cpu, Library, UserRound, BrainCircuit, Network, Workflow, Hand, ShieldCheck, PanelsTopLeft]
const views = [ ['overview','全貌','Overview'], ['understanding','個人理解','Understanding'], ['library','圖書館','Library'], ['journeys','運作旅程','Journeys'], ['roadmap','落地路線','Roadmap'], ['decisions','設計取捨','Design choices'] ] as const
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
  const selected=atlasSystems.find(s=>s.id===selection)
  const selectedModel=atlasModelViews.find(m=>`#${m.id}`===location.hash)
  const capabilities=(ids:string[])=>ids.flatMap(id=>{const node=byId.get(id);return node&&visibleCapability(bundle,node,mode)?[node]:[]})
  const pageLink=(id:string)=> <Link key={id} to={href(`/docs/handbook/${id}`)}>{id}<ArrowUpRight size={14} aria-hidden /></Link>
  const source=(path:string)=> <span className="atlas-source" key={path}><code>{path}</code>{sourceActions?.({source_path:path,line:1})}</span>
  const jump=(system:AtlasSystem)=> <Link key={system.id} to={href(`/docs/handbook/architecture-atlas#${system.id}`)}>{system.name}<ArrowUpRight size={14} aria-hidden /></Link>
  const note=(children:ReactNode)=> <div className="atlas-note">{children}</div>
  const heading=(level:string,title:string)=> <div className="atlas-heading"><span>{level}</span><h2>{title}</h2></div>
  const relatedNodes=(ids:string[])=>ids.flatMap(id=>{const n=byId.get(id);return n&&!isLegacyCapability(bundle,n)?[n]:[]})
  const connector=(text:string,returning=false)=><div className="atlas-connector">{returning?<CornerUpLeft size={16} aria-hidden/>:<ArrowDown size={16} aria-hidden/>}<span>{text}</span></div>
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
  const systemStrips=(s:AtlasSystem,design=false)=>{
    const story=systemNarrative[s.id];const current=relatedNodes(s.capabilities).some(n=>visibleCapability(bundle,n,'current'))
    return <div className="atlas-strips atlas-system-narrative"><AtlasStrip tone={current?'current':'unrecorded'} label={current?pick('已有實作支點','Existing implementation foundations'):pick('目前映射未另列實作支點','No current foundation recorded in this mapping')}>{current?txt(story.foundation):pick('請查看正式能力與證據；不由敘事推定已實作。','Inspect canonical capabilities and evidence; prose does not establish implementation.')}</AtlasStrip><AtlasStrip tone="future" label={pick('完整目標／未來方向','Full goal / future direction')}>{txt(story.direction)}</AtlasStrip>{design&&<AtlasStrip tone="design" label={pick('設計取捨','Design choices')}>{txt(story.design)}{story.decision&&<div className="atlas-links"><Link to={href('/docs/decisions')}>{story.decision} · {(Array.isArray(bundle.decisions)?bundle.decisions:bundle.decisions.decisions).find(d=>d.id===story.decision)?.status??'unrecorded'}</Link></div>}</AtlasStrip>}</div>
  }
  const systemDetail=(s:AtlasSystem)=> <div className="atlas-view" data-atlas-system={s.id}>
    {heading('L2 / '+s.id,s.name+' / '+txt(s.title))}
    {systemStrips(s,true)}
    {heading('INVARIANTS / '+pick('不能被簡化掉的規則','Rules that must survive simplification'),pick('保留語意與操作邊界','Preserve semantic and operational boundaries'))}
    <div className="atlas-number-list">{s.guards.map((g,i)=><article className="atlas-invariant-card atlas-tone-design" key={g.rule[0]} data-atlas-invariant><span className="atlas-step">{i+1}</span><div><div>{txt(g.rule)}</div><div className="atlas-guard"><div className="atlas-kicker">{pick('守它的測試或票','Guarding tests or tickets')}</div>{g.evidence.length?g.evidence.map(source):g.caveat?null:<p>{pick('尚無守護測試記錄。','No guarding test recorded.')}</p>}{g.caveat&&<p>{txt(g.caveat)}</p>}</div></div></article>)}</div>
    <p>{pick('測試路徑與工單是證據入口；局部測試或關聯工單不代表整條不變量已被守住，也不代表 Owner 產品驗收。','Tests and tickets are evidence entry points. Partial tests or related tickets do not establish a complete invariant or Owner product acceptance.')}</p>
    <details><summary>WHAT / HOW / WHY</summary><dl className="atlas-explain"><dt>WHAT</dt><dd>{txt(s.what)}</dd><dt>HOW</dt><dd>{txt(s.how)}</dd><dt>WHY</dt><dd>{txt(s.why)}</dd></dl></details>
    <details><summary>{pick('程式／Docs 證據與映射','Code / Docs evidence and mapping')}</summary><p>Atlas node id ↔ capability id ↔ Docs / code / test / ADR</p><div className="atlas-links">{s.pages.map(pageLink)}</div>{s.code.map(source)}</details>
    <details className="atlas-evidence-disclosure" open={location.hash.startsWith('#capability-')||mode!=='current'||undefined}><summary>{pick('L4｜能力、進度、工程驗證與產品驗收','L4 | Capabilities, progress, engineering checks and product acceptance')}</summary>{capList(s.capabilities,true)}</details>
    <div className="atlas-links"><button className="atlas-back-bottom" type="button" onClick={()=>changeView('overview')}><ArrowLeft size={16} aria-hidden/>{pick('返回全貌','Back to overview')}</button>{['atlas.self','atlas.memory'].includes(s.id)&&<button onClick={()=>changeView('understanding')}>{pick('個人理解四層','Four understanding responsibilities')}</button>}{s.id==='atlas.sources'&&<button onClick={()=>changeView('library')}>{pick('Library 七環節','Seven Library stages')}</button>}</div>
  </div>
  return <section className="architecture-atlas" data-testid="architecture-atlas" lang={english?'en':'zh-TW'}>
    <div className="atlas-toolbar"><div><Layers size={18} aria-hidden/><span>SAI / ARCHITECTURE ATLAS · V3</span></div><div className="atlas-modes" role="group" aria-label={pick('架構視角','Architecture perspective')}>{modes.map(m=><button key={m.id} type="button" aria-pressed={mode===m.id} onClick={()=>setMode(m.id)}>{txt(m.label)}</button>)}</div></div>
    <p className="atlas-subtitle">{pick('共同資料基礎 · 連續協作 · 受治理行動 · 從結果修正','Shared data foundations · continuous collaboration · governed action · learning from outcomes')}</p>
    <div className="atlas-legend"><span className="is-current">{pick('已有實作支點','Existing foundations')}</span><span className="is-future">{pick('既有方向／未完成','Planned direction / unfinished')}</span><span className="is-design">{pick('設計方向／待落地','Design direction / to be realized')}</span></div>
    <p className="atlas-reading-note">{pick('綠色是支點，藍色是未完成或深化方向，紫色是設計取捨；工程驗證、設計 accepted 與 Owner 產品驗收分開。現況、理想與差距共用正式能力資料。','Green marks foundations, blue unfinished or further development, and purple design choices. Engineering checks, accepted design and Owner product acceptance remain separate. Current, Ideal and Gaps share canonical capabilities.')}</p>
    <nav className="atlas-nav" aria-label={pick('Atlas 閱讀入口','Atlas reading views')}>{views.map(([id,zh,en],i)=>{const Icon=[Layers,BrainCircuit,Library,Workflow,Route,GitCompareArrows][i];return <button key={id} type="button" aria-pressed={!selected&&!selectedModel&&view===id} onClick={()=>changeView(id)}><Icon size={16} aria-hidden/>{pick(zh,en)}</button>})}</nav>
    {selected||selectedModel?<><button className="atlas-back" type="button" onClick={()=>changeView('overview')}><ArrowLeft size={16} aria-hidden/>{pick('返回全貌','Back to overview')}</button>{selected?systemDetail(selected):selectedModel&&<div className="atlas-view" data-atlas-model-detail={selectedModel.id}>{heading('四模型 / '+pick('設計方向','Design intent'),selectedModel.name+' / '+txt(selectedModel.title))}<div className="atlas-strips"><AtlasStrip tone={processLens(bundle,selectedModel.capabilities,'foundation')} label={pick('現有局部支點','Existing partial foundations')}>{txt(selectedModel.foundation)}</AtlasStrip><AtlasStrip tone="future" label={pick('完整目標／未來方向','Full goal / future direction')}>{txt(selectedModel.body)}</AtlasStrip><AtlasStrip tone="design" label={pick('設計方向','Design intent')}>{txt(selectedModel.design)}</AtlasStrip></div>{note(txt(selectedModel.boundary))}<details className="atlas-evidence-disclosure"><summary>{pick('相關局部能力與證據','Related partial capabilities and evidence')}</summary>{capList(selectedModel.capabilities)}</details><button className="atlas-back-bottom" onClick={()=>changeView('overview')}><ArrowLeft size={16} aria-hidden/>{pick('返回全貌','Back to overview')}</button></div>}</>:<>
      {view==='overview'&&<div data-atlas-view="overview">
        {heading('L0 / '+pick('一個長期認知夥伴','A long-term cognitive partner'),pick('讓知識、個人脈絡與經驗，持續改善真實協作','Knowledge, personal context and experience improve real collaboration'))}
        <div className="atlas-grid atlas-entry-grid">{[
          {Icon:UserRound,title:pick('你與長期工作','You and ongoing work'),text:pick('目標、問題、選擇、限制與回饋','Goals, questions, choices, constraints and feedback')},
          {Icon:MessagesSquare,title:pick('協作入口','Collaboration entry points'),text:pick('對話、文件、擷取與任務','Conversations, documents, capture and tasks')},
          {Icon:Globe,title:pick('外部世界','The outside world'),text:pick('來源、模型與工具；取得、外送及動作受授權限制','Sources, models and tools; grants bound acquisition, egress and action')},
        ].map(({Icon,title,text})=><div className="atlas-card" key={title}><div className="atlas-card-title"><Icon size={18} aria-hidden/><strong>{title}</strong></div><p>{text}</p></div>)}</div>
        {connector(pick('請求、材料與明確授權','Requests, material and explicit authorization'))}
        <div className="atlas-boundary"><div className="atlas-kicker">WORKSPACE / {pick('同一個人的資料基礎','One person’s data foundation')}</div><h3>{pick('有型別的物件、來源與關係','Typed objects, provenance and relationships')}</h3>
          <div className="atlas-types">{['Source / Segment','Claim / Evidence','Personal Context','Outcome / CASE','PATTERN / PROCEDURE','GOAL / PROJECT','Shelf / Alias'].map(type=><span key={type}>{type}</span>)}</div>
          <div className="atlas-strips atlas-two-col"><div className="atlas-strip is-current"><span>{pick('現有物件與局部支點','Existing objects and partial foundations')}</span><div>{pick('多種物件與 store 各自保留範圍、來源與生命週期；實作範圍見各系統的正式能力記錄。','Objects and stores retain their own scope, provenance and lifecycle. Inspect each system’s canonical capabilities for implementation scope.')}</div></div><div className="atlas-strip is-design"><span>{pick('共同契約與設計方向','Shared contracts and design intent')}</span><div>{pick('Task 歸 Personal Context；假說共用契約與審查畫面、各自儲存。設計決策與實作進度分開。','Task belongs to Personal Context; hypotheses share a contract and review surface, with per-kind stores. Design decisions and implementation progress remain separate.')}</div><div className="atlas-links">{['ADR-084','ADR-085'].map(id=>{const all=Array.isArray(bundle.decisions)?bundle.decisions:bundle.decisions.decisions;return <Link key={id} to={href('/docs/decisions')}>{id} · {all.find(d=>d.id===id)?.status??pick('未記錄','unrecorded')}</Link>})}</div></div></div>
          <details><summary>{pick('四模型：同一資料基礎的四種認知責任','Four models: four cognitive responsibilities over one data foundation')}</summary><div className="atlas-grid atlas-model-grid">{[
            {id:'atlas.self',name:'Self Model',Icon:UserRound,text:pick('你是誰，如何做取捨','Who you are and how you choose')},
            {id:'atlas.model.world',name:'World Model',Icon:Globe,text:pick('你所在的情境與世界','Your situation and the world')},
            {id:'atlas.knowledge',name:'Knowledge Model',Icon:Network,text:pick('知道什麼，依據為何','What is known and on what basis')},
            {id:'atlas.model.goal',name:'Goal Model',Icon:Flag,text:pick('往哪裡走，如何判斷成功','Direction and criteria for success')},
          ].map(({id,name,Icon,text})=><Link className="atlas-card atlas-model" data-atlas-model={id} key={id} to={href(`/docs/handbook/architecture-atlas#${id}`)}><div className="atlas-card-title"><Icon size={18} aria-hidden/><strong>{name}</strong><ArrowUpRight size={15} aria-hidden/></div><p>{text}</p></Link>)}</div><p>{pick('四張視角不代表四份重複資料庫；九系統是導航視角，也不代表九個獨立服務。完整 World Model 仍是設計方向，Task 連續性不取代它。','Four views do not mean four duplicate databases; nine navigation systems do not mean nine separate services. A complete World Model remains design intent; Task continuity does not replace it.')}</p></details>
        </div>
        {connector(pick('有界選取，保留依據、適用範圍與未知','Bounded selection preserves evidence, scope and unknowns'))}
        {heading('PROCESS / '+pick('一條協作主幹','One collaboration backbone'),pick('從材料到建議、行動與結果','From material to recommendations, action and outcomes'))}
        <div className="atlas-process">{atlasProcess.map((step,i)=>{const lens=processLens(bundle,step.capabilities,step.intent);return <div className={`atlas-process-card is-${lens}`} key={step.title[1]}><span className="atlas-step">{String(i+1).padStart(2,'0')}</span><div><div className="atlas-row"><strong>{txt(step.title)}</strong><span className="atlas-process-badge"><i aria-hidden/>{txt(lensLabels[lens])}</span></div><p>{txt(step.body)}</p><div className="atlas-process-systems">{step.prefix&&<span>{step.prefix} + </span>}{step.systems.map((id,j)=><Fragment key={id}>{j>0&&<span>{j===1&&!step.prefix?' + ':' / '}</span>}<Link to={href(`/docs/handbook/architecture-atlas#${id}`)}>{atlasSystems.find(s=>s.id===id)!.name}</Link></Fragment>)}</div></div></div>})}</div>
        {connector(atlasProcess.some(s=>s.capabilities.some(id=>byId.get(id)?.status!=='shipped'))?pick('結果回到資料、假說、目標與下一次協作；整體閉環仍未完成','Outcomes return to data, hypotheses, goals and the next collaboration; the full loop remains unfinished'):pick('結果回到資料、假說、目標與下一次協作；閉環驗收見關聯能力','Outcomes return to data, hypotheses, goals and the next collaboration; inspect related capabilities for full-loop acceptance'),true)}
        <div className="atlas-governance"><ShieldCheck size={19} aria-hidden/><div><strong>{pick('治理貫穿全程','Governance spans the entire flow')}</strong><p>{pick('所有權、來源、同意、預算、撤銷、確認與稽核；共同欄位加用途 profile，保留各入口的實際閘門。','Ownership, provenance, consent, budgets, revocation, confirmation and audit; shared fields plus purpose profiles retain each entry point’s actual gate.')}</p></div></div>
        <div className="atlas-grid atlas-entry-grid">{[
          {Icon:KeyRound,title:pick('Grant / 事前授權','Grant / Prior authorization'),text:pick('誰能對什麼做什麼；目的、範圍、Provider／工具、預算、到期與撤銷。','Who may do what to which target; purpose, scope, provider/tool, budget, expiry and revocation.')},
          {Icon:Save,title:pick('Checkpoint / 工作進度','Checkpoint / Work progress'),text:pick('保存階段、已完成內容與恢復資訊；不代表動作授權。','Keep stages, completed work and recovery information; this does not authorize action.')},
          {Icon:ReceiptText,title:pick('Receipt / 實際結果','Receipt / Actual effects'),text:pick('動作、對象、結果、副作用與回退狀態；不能用 checkpoint 取代。','Record actions, targets, results, side effects and rollback state; a checkpoint cannot substitute for a receipt.')},
        ].map(({Icon,title,text})=><div className="atlas-card" key={title}><div className="atlas-card-title"><Icon size={18} aria-hidden/><strong>{title}</strong></div><p>{text}</p></div>)}</div>
        {note(pick('Library grant／checkpoint 是局部實例；共同授權契約見 ADR-085，跨入口相容性與行動收據依各自能力驗證。','Library grants/checkpoints are partial examples. ADR-085 defines shared authorization; cross-entry compatibility and action receipts require their own capability verification.'))}
        <details><summary>Kernel / Workspace / Pack</summary><p>{pick('協作主幹跨越多個系統，不全是 Runtime 內部流程。Runtime 依範圍選取 Workspace 資料組裝情境；外部模型、來源取得與工具動作另受用途專屬授權閘門限制。流程色彩區分現有支點、設計與未來方向，不表示整段已完成或產品已驗收；逐項進度見系統能力與證據。','The collaboration backbone crosses systems; it is not entirely internal to Runtime. Runtime selects scoped Workspace data to assemble context; external models, source acquisition and tool actions require purpose-specific authorization gates. Flow colors distinguish existing foundations, design and future directions, not whole-stage completion or product acceptance. Inspect system capabilities and evidence for individual progress.')}</p><div className="atlas-grid atlas-entry-grid">{[
          ['Kernel',pick('可重用程式與認知契約；個人資料不得成為 Kernel 邏輯。','Reusable code and cognitive contracts; personal data never becomes Kernel logic.')],
          ['Workspace',pick('個人認知資料邊界；可攜、更正與共享受明確範圍限制。','A personal cognitive data boundary; portability, correction and sharing remain explicitly scoped.')],
          ['Knowledge Pack',pick('可攜領域知識；安裝、更新、信任與跨範圍引用依正式規劃完成，不自動繼承個人資料。','Portable domain knowledge; installation, updates, trust and cross-scope references follow the approved plan, without inheriting personal data.')],
        ].map(([title,text])=><div className="atlas-card" key={title}><strong>{title}</strong><p>{text}</p></div>)}</div>{capList(['kernel-workspace'])}</details>
        {heading('L1 → L2',pick('九個系統，按責任深入','Nine systems, explored by responsibility'))}
        <div className="atlas-grid atlas-system-grid">{atlasSystems.map((s,i)=>{const Icon=icons[i];return <Link className="atlas-card atlas-system" key={s.id} to={href(`/docs/handbook/architecture-atlas#${s.id}`)} data-atlas-link={s.id}><div><Icon size={21} aria-hidden/><ArrowUpRight size={16} aria-hidden/></div><strong>{s.name}</strong><span>{txt(s.title)}</span>{systemStrips(s)}<small>{pick('深入查看不變量、能力與證據','Explore invariants, capabilities and evidence')}</small></Link>})}</div>
      </div>}
      {view==='understanding'&&<AtlasUnderstanding bundle={bundle} english={english} evidence={capList}/>}
      {view==='library'&&<AtlasLibrary bundle={bundle} english={english} evidence={capList}/>}
      {view==='journeys'&&<div className="atlas-view" data-atlas-view="journeys">{heading('L3',pick('五條端到端運作旅程','Five end-to-end journeys'))}{journeys.map(j=><section className="atlas-journey" key={j.id} id={j.id}><h3>{txt(j.title)}</h3><ol>{j.steps.map(step=><li key={step[0]}>{txt(step)}</li>)}</ol>{note(txt(j.boundary))}<div className="atlas-links">{j.systems.map(id=>jump(atlasSystems.find(s=>s.id===id)!))}</div><details><summary>{pick('逐項查看實作與差距','Inspect implementation and gaps per capability')}</summary>{capList(j.capabilities)}</details></section>)}</div>}
      {view==='roadmap'&&<AtlasRoadmap bundle={bundle} english={english} evidence={capList} goal={horizonText}/>}
      {view==='decisions'&&<AtlasDesignChoices bundle={bundle} english={english} evidence={capList} legacy={<details><summary>{pick('Legacy 與證據限制','Legacy and evidence limitations')}</summary><p>{pick('舊 canonical Scene 描述部分 Legacy 元件；Atlas 不改標 current。PR-only 及產品驗收只依明確正式證據；缺資料就標未另列。','Old canonical Scenes describe some Legacy components; Atlas never relabels them current. PR-only and product acceptance require explicit canonical evidence; missing records remain unrecorded.')}</p><div className="atlas-links">{pageLink('legacy')}</div>{source('docs/source/scenes/sai.yaml')}{source('docs/reports/ideal-atlas-review-2026-10-29.md')}</details>}/>}

    </>}
    <div className="atlas-footer">{pick('資料生成時間','Bundle generated')}: {bundle.generated_at??'—'} · SPEC {bundle.spec.system.version}<br/>{pick('圖版源自桌面 V3；Docs 整合為本分支工作，待 Owner 驗收。','Based on desktop V3; this branch’s Docs integration awaits Owner acceptance.')}</div>
    <div className="atlas-sr" aria-live="polite">{selected?.name??selectedModel?.name??views.find(v=>v[0]===view)?.[english?2:1]} · {txt(modes.find(m=>m.id===mode)!.label)}</div>
  </section>
}
