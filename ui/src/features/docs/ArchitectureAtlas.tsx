import { Fragment, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowDown, ArrowLeft, ArrowUpRight, BrainCircuit, CornerUpLeft, Cpu, Flag, Globe, Hand, KeyRound, Layers, Library, MessagesSquare, Network, PanelsTopLeft, ReceiptText, Save, ShieldCheck, UserRound, Workflow } from 'lucide-react'
import { atlasModelViews, atlasProcess, atlasSystems, journeys, libraryDesign, libraryStages, understandingLayers, type AtlasSystem } from './atlasData'
import { acceptanceText, atlasCapabilityHref, isLegacyCapability, localText, processLens, roadmapCapabilityHref, roadmapNodes, stateEvidence, visibleCapability, type AtlasMode, type LocalText } from './atlasModel'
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
  const selectedModel=atlasModelViews.find(m=>`#${m.id}`===location.hash)
  const capabilities=(ids:string[])=>ids.flatMap(id=>{const node=byId.get(id);return node&&visibleCapability(bundle,node,mode)?[node]:[]})
  const pageLink=(id:string)=> <Link key={id} to={href(`/docs/handbook/${id}`)}>{id}<ArrowUpRight size={14} aria-hidden /></Link>
  const source=(path:string)=> <span className="atlas-source" key={path}><code>{path}</code>{sourceActions?.({source_path:path,line:1})}</span>
  const jump=(system:AtlasSystem)=> <Link key={system.id} to={href(`/docs/handbook/architecture-atlas#${system.id}`)}>{system.name}<ArrowUpRight size={14} aria-hidden /></Link>
  const note=(children:ReactNode)=> <div className="atlas-note">{children}</div>
  const heading=(level:string,title:string)=> <div className="atlas-heading"><span>{level}</span><h2>{title}</h2></div>
  const relatedNodes=(ids:string[])=>ids.flatMap(id=>{const n=byId.get(id);return n&&!isLegacyCapability(bundle,n)?[n]:[]})
  const strips=(ids:string[])=>{
    const related=relatedNodes(ids)
    return <div className="atlas-strips">{(['current','gaps'] as const).map(perspective=>{
      const list=related.filter(n=>visibleCapability(bundle,n,perspective))
      return <div key={perspective} className={`atlas-strip is-${perspective==='current'?'current':'future'}`}><span>{perspective==='current'?pick('現有支點（含進行中）','Current foundations (including work in progress)'):pick('未完成／待驗收','Unfinished / awaiting acceptance')}</span><div>{list.length?list.map(n=>english?n.id.replaceAll('-',' '):n.title).join(' · '):pick('此映射未另列','Not separately recorded in this mapping')}</div></div>
    })}</div>
  }
  const stageBadge=(ids:string[])=>{
    const list=relatedNodes(ids);const pending=list.filter(n=>visibleCapability(bundle,n,'gaps')).length
    if(!list.length)return <span className="atlas-tag">{pick('目前相關能力未另列','Current related capabilities not separately recorded')}</span>
    return <span className={`atlas-tag ${pending?'is-future':'is-shipped'}`}>{pending?pick(`${pending} 項相關能力未完成／待驗收`,`${pending} related capabilities unfinished / awaiting acceptance`):pick('已有相關支點；非整段驗收','Related foundations; not whole-stage acceptance')}</span>
  }
  const connector=(text:string,returning=false)=><div className="atlas-connector">{returning?<CornerUpLeft size={16} aria-hidden/>:<ArrowDown size={16} aria-hidden/>}<span>{text}</span></div>
  const processLabels:Record<string,LocalText>={current:['已有實作支點','Existing implementation foundations'],design:['設計方向／待落地','Design direction / to be realized'],future:['既有方向／未完成','Planned direction / unfinished'],unrecorded:['相關能力未另列','Related capabilities unrecorded']}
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
    {strips(s.capabilities)}
    <div className="atlas-links">{s.pages.map(pageLink)}</div>
    <details><summary>{pick('不變量與守護依據','Invariants and guarding evidence')}</summary>{s.guards.map(g=><div className="atlas-invariant" key={g.rule[0]}><strong>{txt(g.rule)}</strong><div>{pick('守它的測試或票','Guarding tests or tickets')}</div>{g.evidence.length?g.evidence.map(source):<span>{pick('尚無守護測試記錄','No guarding test recorded')}</span>}{g.caveat&&<p>{txt(g.caveat)}</p>}</div>)}{note(pick('測試路徑是證據入口，不代表本次重驗了所有產品行為；ADR 是設計依據。','Test paths are evidence entry points, not a claim that all product behavior was retested here; ADRs establish design intent.'))}</details>
    <details><summary>{pick('程式位置','Code locations')}</summary>{s.code.map(source)}</details>
    {heading('L4',pick('能力、進度與證據','Capabilities, progress and evidence'))}{capList(s.capabilities,true)}
  </div>
  return <section className="architecture-atlas" data-testid="architecture-atlas" lang={english?'en':'zh-TW'}>
    <div className="atlas-toolbar"><div><Layers size={18} aria-hidden/><span>SAI / ARCHITECTURE ATLAS</span></div><div className="atlas-modes" role="group" aria-label={pick('架構視角','Architecture perspective')}>{modes.map(m=><button key={m.id} type="button" aria-pressed={mode===m.id} onClick={()=>setMode(m.id)}>{txt(m.label)}</button>)}</div></div>
    {note(pick('現況預設讀取本分支 generated docs bundle 的 ROADMAP／CURRENT_STATE；理想與差距共用同一份能力。進度、工程驗證與產品驗收分開。','Current reads this branch’s generated ROADMAP/CURRENT_STATE bundle; Ideal and Gaps use the same capabilities. Progress, engineering verification and product acceptance remain distinct.'))}
    <div className="atlas-legend"><span className="is-current">{pick('綠：現有支點','Green: current foundations')}</span><span className="is-future">{pick('藍：未完成能力','Blue: unfinished capabilities')}</span><span className="is-design">{pick('紫：設計與邊界','Purple: design and boundaries')}</span></div>
    <nav className="atlas-nav" aria-label={pick('Atlas 閱讀入口','Atlas reading views')}>{views.map(([id,zh,en])=><button key={id} type="button" aria-pressed={!selected&&!selectedModel&&view===id} onClick={()=>changeView(id)}>{pick(zh,en)}</button>)}</nav>
    {selected||selectedModel?<><button className="atlas-back" type="button" onClick={()=>changeView('overview')}><ArrowLeft size={16} aria-hidden/>{pick('返回全貌','Back to overview')}</button>{selected?systemDetail(selected):selectedModel&&<div data-atlas-model-detail={selectedModel.id}>{heading('L2 / '+selectedModel.id,selectedModel.name+' · '+txt(selectedModel.title))}<div className="atlas-strip is-design"><span>{pick('認知責任／設計方向','Cognitive responsibility / design intent')}</span><div>{txt(selectedModel.body)}</div></div>{note(txt(selectedModel.boundary))}{strips(selectedModel.capabilities)}{heading('L4',pick('相關局部能力與證據','Related partial capabilities and evidence'))}{capList(selectedModel.capabilities)}</div>}</>:<>
      {view==='overview'&&<>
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
        <div className="atlas-process">{atlasProcess.map((step,i)=>{const lens=processLens(bundle,step.capabilities,step.intent);return <div className={`atlas-process-card is-${lens}`} key={step.title[1]}><span className="atlas-step">{String(i+1).padStart(2,'0')}</span><div><div className="atlas-row"><strong>{txt(step.title)}</strong><span className="atlas-process-badge"><i aria-hidden/>{txt(processLabels[lens])}</span></div><p>{txt(step.body)}</p><div className="atlas-process-systems">{step.prefix&&<span>{step.prefix} + </span>}{step.systems.map((id,j)=><Fragment key={id}>{j>0&&<span>{j===1&&!step.prefix?' + ':' / '}</span>}<Link to={href(`/docs/handbook/architecture-atlas#${id}`)}>{atlasSystems.find(s=>s.id===id)!.name}</Link></Fragment>)}</div></div></div>})}</div>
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
        <div className="atlas-grid">{atlasSystems.map((s,i)=>{const Icon=icons[i];return <Link className="atlas-card atlas-system" key={s.id} to={href(`/docs/handbook/architecture-atlas#${s.id}`)} data-atlas-link={s.id}><div><Icon size={21} aria-hidden/><ArrowUpRight size={16} aria-hidden/></div><strong>{s.name}</strong><span>{txt(s.title)}</span>{strips(s.capabilities)}<small>{capabilities(s.capabilities).length} {pick('項能力符合目前篩選；點入查看證據','capabilities match this filter; open for evidence')}</small></Link>})}</div>
      </>}
      {view==='understanding'&&<>{heading('L2 / Self',pick('四層責任，一條可追溯的理解過程','Four responsibilities in one traceable understanding process'))}
        <div className="atlas-card atlas-card-title"><MessagesSquare size={18} aria-hidden/>{pick('長期對話、真實選擇與回饋','Long-term conversations, real choices and feedback')}</div>
        {connector(pick('保留來源與情境','Preserve provenance and context'))}
        <div className="atlas-layers">{understandingLayers.map((s,i)=><Fragment key={s.name}>{i>0&&connector('')}<div className="atlas-card"><div className="atlas-row"><span>{String(i+1).padStart(2,'0')} / {s.name}</span>{stageBadge([s.capability])}</div><p>{txt(s.text)}</p><Link className="atlas-inline-link" to={href(atlasCapabilityHref(s.capability))} onClick={()=>setMode('ideal')}>{s.capability}<ArrowUpRight size={14} aria-hidden/></Link></div></Fragment>)}</div>
        <div className="atlas-strip is-design"><span>{pick('驗證結果回到 Evidence 與 Inference','Validation feeds Evidence and Inference')}</span><div>{pick('保留假說版本、反例、替代解釋與修正理由；四層不強制變成四個 store，時間戳本身也不表示驗證完成。','Retain hypothesis versions, counterexamples, alternative explanations and revision reasons; four layers do not require four stores, and a timestamp alone does not establish validation.')}</div></div>
        {heading('FEEDBACK',pick('先分清楚訊號在回答什麼','Distinguish what each signal answers'))}
        <div className="atlas-grid">{[
          [pick('想起後用上了','Recalled and used'),pick('USED 衡量喚回的相關性與用途。','USED measures relevance and recall utility.')],
          [pick('回答有幫助','The answer helped'),pick('helpful 衡量主觀效用，不直接證明主張為真。','helpful measures subjective utility, not whether a claim is true.')],
          [pick('本人更正','Owner correction'),pick('修訂本人陳述；不自動證明外部因果。','Revise personal statements; this does not automatically establish external causality.')],
        ].map(([title,text])=><div className="atlas-card" key={title}><strong>{title}</strong><p>{text}</p></div>)}</div>
        {note(pick('保存訊號類型、對象、來源、情境與時間，再判斷能更新什麼；不寫死更新規則。支持與反例計數是摘要，需檢查獨立性；不產生 confidence 分數。','Keep signal type, target, source, context and time, then determine what it may update; the update rule remains open. Support and counterexample counts are summaries requiring independence checks, never a confidence score.'))}
        <div className="atlas-grid">{[
          [pick('解釋','Explanation'),pick('能否說明已觀察的現象？','Can it explain what has been observed?')],
          [pick('預測','Prediction'),pick('能否事前留下可檢驗預期，再對照實際結果？','Can it freeze testable expectations before comparing outcomes?')],
          [pick('因果支持','Causal support'),pick('是否足以支持方法造成結果？','Is there enough support that the method caused the outcome?')],
        ].map(([title,text])=><div className="atlas-card" key={title}><strong>{title}</strong><p>{text}</p></div>)}</div>
        <details><summary>{pick('與 Memory 學習鏈的關係','Relationship to the Memory learning chain')}</summary><p>Outcome → {pick('可信 History','trusted History')} → CASE → {pick('候選 PATTERN／PROCEDURE','PATTERN / PROCEDURE candidates')} → {pick('人確認 → 有界回想','human confirmation → bounded recall')}</p><p>{pick('可以共用審查元件與證據引用；PROCEDURE 是做法，不等於確認後的 PATTERN。個人陳述、經驗觀察與領域提案的生命週期分開。','Review components and evidence references can be shared. PROCEDURE is a method, not a confirmed PATTERN. Personal statements, experience observations and domain proposals retain distinct lifecycles.')}</p></details>
        <div className="atlas-links">{jump(atlasSystems[2])}{jump(atlasSystems[3])}{pageLink('personal-context')}</div>{capList(['hypothesis-contract','prediction-ledger','epistemic-engine'])}</>}
      {view==='library'&&<>{heading('L2 / Library',pick('七環節，同一條工作主幹','Seven responsibilities in one working flow'))}{note(pick('Govern 跨層；Retrieve 與 Maintain 持續作用。以下能力是相關支點，不代表各環節理想品質全部完成。','Govern spans layers; Retrieve and Maintain continue throughout. Mapped capabilities are foundations, not proof that each ideal stage is complete.'))}{libraryStages.map((s,i)=><details key={s.name} className="atlas-stage" open={i===0||undefined}><summary>{String(i+1).padStart(2,'0')} / {s.name}</summary><p>{txt(s.text)}</p><div className="atlas-strips"><div className="atlas-strip is-future"><span>{pick('完整目標；非完成宣告','Full goal; not a completion claim')}</span><div>{txt(libraryDesign[i].goal)}</div></div><div className="atlas-strip is-design"><span>{pick('實作取捨與驗證方向','Implementation choices and evaluation')}</span><div>{txt(libraryDesign[i].approach)}</div></div></div>{capList([s.capability])}</details>)}<div className="atlas-boundary"><h3>{pick('衍生物：快取與紀錄','Derived artifacts: caches and records')}</h3><p>{pick('三種情況自動升格為紀錄：被引用進本人保留的回答；被本人手改；被本人接受的整理提案所依據。其餘為快取，過時後在有效授權與預算內重算。紀錄只增版本、不覆蓋，不加新按鈕。此為 V3 設計決定，不宣稱維護閉環已實作。','Three events promote an artifact to a record: citation in an Owner-retained answer, an Owner edit, or use as the basis of an accepted organization proposal. Other artifacts are caches; stale ones recompute only under valid authorization and budget. Records gain versions, never silent overwrites, with no new button. This is a V3 design decision, not an implemented maintenance loop.')}</p><p>{pick('JSONL 是否換 SQLite，在 LIB-IDEAL-008 開工前審，時機可能早於 v3.5。','Review JSONL versus SQLite before LIB-IDEAL-008 begins; storage timing may precede v3.5.')}</p></div>{note(pick('工單連結與狀態只引用 canonical Roadmap，不複製桌面 V3 的歷史 Notion 狀態。未實作票不得標成已交付。','Ticket links and progress come only from the canonical Roadmap, not the desktop V3’s historical Notion snapshot. Unimplemented tickets are never labeled shipped.'))}{capList(['knowledge-library','source-alias-ui','essence-synthesis'])}</>}
      {view==='journeys'&&<>{heading('L3',pick('五條端到端運作旅程','Five end-to-end journeys'))}{journeys.map(j=><section className="atlas-journey" key={j.id} id={j.id}><h3>{txt(j.title)}</h3><ol>{j.steps.map(step=><li key={step[0]}>{txt(step)}</li>)}</ol>{note(txt(j.boundary))}<div className="atlas-links">{j.systems.map(id=>jump(atlasSystems.find(s=>s.id===id)!))}</div><details><summary>{pick('逐項查看實作與差距','Inspect implementation and gaps per capability')}</summary>{capList(j.capabilities)}</details></section>)}</>}
      {view==='roadmap'&&<>{heading('L4 / Roadmap',pick('同一能力的版本與里程碑','Versions and milestones for the same capabilities'))}<p>{pick('如何運作解釋 WHAT／HOW／WHY；Roadmap 說明進度與里程碑。兩者使用相同 capability id。','How it works explains WHAT/HOW/WHY; Roadmap explains progress and milestones. Both use the same capability ids.')}</p><div className="atlas-links"><Link to={href('/docs/roadmap')}>{pick('開啟完整 Roadmap','Open full Roadmap')}<ArrowUpRight size={14} aria-hidden/></Link>{pageLink('roadmap')}</div>{roadmap?.horizons?.map(h=><details key={h.id}><summary>{english?h.id:h.title}</summary>{horizonText(h.id,h.proves,h.criterion)}{h.id==='v3.5'&&note(pick('儲存時機可能提前；LIB-IDEAL-008 開工前另審。','Storage may move earlier; review before LIB-IDEAL-008 starts.'))}{capList(nodes.filter(n=>n.horizon===h.id).map(n=>n.id))}</details>)}</>}
      {view==='decisions'&&<>{heading('L4 / Design',pick('設計依據與未解問題','Design basis and open questions'))}<div className="atlas-decisions">{['ADR-084','ADR-085'].map(id=>{const list=Array.isArray(bundle.decisions)?bundle.decisions:bundle.decisions.decisions;const d=list.find(x=>x.id===id);return <div className="atlas-card" key={id}><div className="atlas-row"><strong>{id}</strong><span>{d?.status??pick('未記錄','Unrecorded')}</span></div><p>{id==='ADR-084'?pick('一份假說共用契約、一個審查畫面、各類各自儲存。支持與反例只作計數；預測不新增觸發。','One hypothesis contract, one review surface, per-kind stores. Support and counterexamples are counts; predictions add no trigger.'):pick('共同授權必填欄位加用途 profile；相容映射與測試屬後續工作，不由 ADR 假定已完成。','Shared required grant fields plus purpose profiles; compatibility mapping and tests are future work, not assumed by the ADR.')}</p><Link to={href('/docs/decisions')}>{pick('閱讀正式決策','Read canonical decision')}</Link></div>})}</div>{capList(['task-continuity','hypothesis-contract','grant-primitive'])}<div className="atlas-boundary"><h3>{pick('保留開放','Kept open')}</h3><p>{pick('回饋如何更新哪種判斷不寫死；Task 細部欄位留給工單；衍生物保存與儲存切換需工程驗證。本頁不新增 accepted SPEC，也不把設計 accepted 當產品已驗收。','Do not freeze how feedback updates judgments; Task fields await tickets; artifact retention and storage changes need engineering verification. This page creates no accepted SPEC and never treats accepted design as product acceptance.')}</p></div><details><summary>{pick('Legacy 與證據限制','Legacy and evidence limitations')}</summary><p>{pick('舊 canonical Scene 描述部分 Legacy 元件；Atlas 不把它改標 current，也不修改舊路由。PR-only 及產品驗收只依明確 canonical 證據；缺資料就標未另列。','Old canonical Scenes describe some Legacy components. Atlas neither relabels them current nor changes legacy routes. PR-only and product acceptance require explicit canonical evidence; missing records stay unrecorded.')}</p>{pageLink('legacy')}{source('docs/source/scenes/sai.yaml')}{source('docs/reports/ideal-atlas-review-2026-10-29.md')}</details></>}
    </>}
    <div className="atlas-footer">{pick('資料生成時間','Bundle generated')}: {bundle.generated_at??'—'} · SPEC {bundle.spec.system.version}<br/>{pick('圖版源自桌面 V3；Docs 整合為本分支工作，待 Owner 驗收。','Based on desktop V3; this branch’s Docs integration awaits Owner acceptance.')}</div>
    <div className="atlas-sr" aria-live="polite">{selected?.name??selectedModel?.name??views.find(v=>v[0]===view)?.[english?2:1]} · {txt(modes.find(m=>m.id===mode)!.label)}</div>
  </section>
}
