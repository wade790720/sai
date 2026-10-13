import { useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, BookOpen, Database, Focus, Home, List, Minus, Plus, RotateCcw, Search, Settings, SlidersHorizontal, X } from 'lucide-react'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import { displayKnowledgeName } from '../../i18n/knowledgeDisplay'
import { getCoreParams } from '../home/coreStateParams'
import type { KnowledgeNavState, KnowledgeSceneViewModel, KnowledgeVisualNode } from './adapter/types'
import { SphereCanvas } from './scene/SphereCanvas'
import { sphereFixture } from './scene/sphereFixture'
import type { CameraCommand } from './scene/CameraRig'
import '../../design/tokens.css'
import '../home/home.css'
import '../home/homeUx.css'
import './sphere-network.css'

function supportsGL(){
 try{const canvas=document.createElement('canvas');const context=canvas.getContext('webgl2');if(!context)return false;context.getExtension('WEBGL_lose_context')?.loseContext();return true}catch{return false}
}

export function SphereNetworkView({scene,nav,selectedId,onSelect,onClear,onEnter,onBack,onRoot,canEnterNode,detail,governance}:{scene:KnowledgeSceneViewModel;nav:KnowledgeNavState;selectedId:string|null;onSelect:(id:string)=>void;onClear:()=>void;onEnter:(id:string)=>void;onBack:()=>void;onRoot:()=>void;canEnterNode:(id:string)=>boolean;detail:(node:KnowledgeVisualNode)=>ReactNode;governance:ReactNode}){
 const {t,i18n}=useTranslation(['knowledge','common','home'])
 const location=useLocation(),navigate=useNavigate(),query=new URLSearchParams(location.search)
 const mock=query.get('network')==='mock',loose=query.get('composition')==='constellation'
 const [dense,setDense]=useState(false),[mockSelection,setMockSelection]=useState<string|null>(null)
 const [focusId,setFocusId]=useState<string|null>(null),[command,setCommand]=useState<CameraCommand>()
 const [nodesOpen,setNodesOpen]=useState(false),[optionsOpen,setOptionsOpen]=useState(false),[detailsOpen,setDetailsOpen]=useState(false),[governanceOpen,setGovernanceOpen]=useState(false),[search,setSearch]=useState('')
 const [glAvailable]=useState(supportsGL)
 const cardRef=useRef<HTMLDivElement>(null),stageRef=useRef<HTMLDivElement>(null),listRef=useRef<HTMLButtonElement>(null)
 const keyboardSelection=useRef<string|null>(null)
 const selection=mock?mockSelection:selectedId
 const displayScene=useMemo(()=>{
  if(mock)return sphereFixture(i18n.language.startsWith('zh'),loose,dense)
  const center=[0,1,2].map(axis=>scene.nodes.length?scene.nodes.reduce((sum,n)=>sum+n.position[axis],0)/scene.nodes.length:0)
  const reach=Math.max(1,...scene.nodes.map(n=>Math.hypot(...n.position.map((v,i)=>v-center[i]))))
  const scale=4.5/reach
  // A uniform presentation transform retains placement topology and identity.
  // No graph layout/clustering, distance meaning or new relations are inferred.
  const nodes=scene.nodes.map(n=>({...n,label:displayKnowledgeName(n.id,n.label,t),position:n.position.map((v,i)=>(v-center[i])*scale*(loose?1.3:1))}))
  return {...scene,nodes,camera:{position:[0,1,loose?20:15],target:[0,0,0]}}
 },[mock,loose,dense,scene,t,i18n.language])
 const selected=displayScene.nodes.find(n=>n.id===selection)
 const filtered=displayScene.nodes.filter(n=>n.label.toLocaleLowerCase().includes(search.toLocaleLowerCase()))
 const move=(action:CameraCommand['action'])=>setCommand(c=>({serial:(c?.serial??0)+1,action}))
 const pick=(id:string)=>{if(mock)setMockSelection(id);else onSelect(id);setDetailsOpen(false)}
 const clear=()=>{if(mock)setMockSelection(null);else onClear();setDetailsOpen(false);setFocusId(null)}
 const reset=()=>{clear();move('reset');stageRef.current?.focus({preventScroll:true})}
 const openRecord=()=>{if(!selected)return;if(mock){setDetailsOpen(true);return}if(canEnterNode(selected.id)){setNodesOpen(false);onEnter(selected.id);setFocusId(null);setDetailsOpen(false);stageRef.current?.focus({preventScroll:true})}else setDetailsOpen(true)}
 const onKey=(e:KeyboardEvent<HTMLDivElement>)=>{
  if(e.target!==e.currentTarget)return
  const map:Record<string,CameraCommand['action']>={ArrowLeft:'left',ArrowRight:'right',ArrowUp:'up',ArrowDown:'down','+':'in','=':'in','-':'out',Home:'reset'}
  if(map[e.key]){e.preventDefault();move(map[e.key])}
  if(e.key==='Enter'&&selection){e.preventDefault();setFocusId(selection)}
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();clear()}
 }
 const switchMode=(isMock:boolean)=>{clear();setSearch('');setDense(false);setFocusId(null);navigate(isMock?'/knowledge?network=mock':'/knowledge');setOptionsOpen(false)}
 const chooseComposition=(isLoose:boolean)=>{setFocusId(null);const next=new URLSearchParams(location.search);if(isLoose)next.set('composition','constellation');else next.delete('composition');navigate(`/knowledge?${next}`,{replace:true})}
 const closeCard=()=>{clear();stageRef.current?.focus({preventScroll:true})}
 const fallback=<div className="ks-fallback" data-testid="sphere-fallback"><h2>{t('sphere.noGL')}</h2><p>{t('sphere.noGLHelp')}</p><button type="button" onClick={()=>setNodesOpen(true)}>{t('sphere.nodes')}</button></div>
 const navItems=[{to:'/',Icon:Home,label:t('home:nav.home')},{to:'/knowledge',Icon:Database,label:t('home:nav.knowledge')},{to:'/docs',Icon:BookOpen,label:t('home:nav.docs')},{to:'/settings',Icon:Settings,label:t('home:nav.settings')}]
 return <div className="sai-home sai-knowledge-space" data-testid="sphere-network" data-mode={mock?'MOCK':'existing'} data-composition={loose?'constellation':'compact'} data-scope={mock?'MOCK.visual.ui006':'existing-scene'} style={{'--ks-material-rim':getCoreParams('idle').light} as React.CSSProperties}>
  <nav className="sai-home__rail" aria-label={t('sphere.navigation')}>{navItems.map(({to,Icon,label})=><Link key={to} to={to} className={`sai-home__rail-btn ${to==='/knowledge'?'is-active':''}`} aria-current={to==='/knowledge'?'page':undefined}><Icon size={18} aria-hidden/><span className="sai-home__rail-label">{label}</span></Link>)}</nav>
  <div className="sai-home__body">
   <header className="sai-home__topbar"><Link className="sai-home__brand" to="/">Sai</Link><div className="sai-home__topbar-right"><LanguageSwitcher className="sai-home__language"/><button type="button" className="ks-icon" data-testid="sphere-options" aria-label={t('sphere.options')} aria-expanded={optionsOpen} onClick={()=>setOptionsOpen(v=>!v)}><SlidersHorizontal size={18} aria-hidden/></button></div></header>
   <main className="ks-stage" ref={stageRef} tabIndex={0} onKeyDown={onKey} aria-label={t('sphere.stageAria')} data-testid="sphere-stage">
    <div className="ks-field">{glAvailable?<SphereCanvas key={`${mock}-${loose}-${dense}-${nav.level}-${nav.domainId}`} scene={displayScene} selectedId={selection} focusId={focusId} onSelect={pick} onDoubleSelect={id=>{if(!mock&&id.startsWith('domain.')&&canEnterNode(id))onEnter(id);else{pick(id);setFocusId(id)}}} command={command} cardRef={cardRef} compact={window.innerWidth<=640} fallback={fallback}/>:fallback}</div>
    <div className="ks-intro">{!mock&&nav.domainId&&<nav className="ks-location" aria-label={t('breadcrumbAria')}><button type="button" onClick={()=>{onRoot();clear()}}>{t('crumb.knowledge')}</button><span>/</span><button type="button" onClick={onBack}>{displayKnowledgeName(nav.domainId,scene.title,t)}</button></nav>}<h1>{t('sphere.title')}</h1><p>{mock?t('sphere.mockNotice'):t('sphere.exampleNotice')}</p></div>
    <div className="ks-browse"><button ref={listRef} className="ks-browse-button" type="button" data-testid="sphere-list-toggle" aria-expanded={nodesOpen} onClick={()=>setNodesOpen(v=>!v)}><List size={16} aria-hidden/>{t('sphere.nodes')}<span>{displayScene.nodes.length}</span></button></div>
    {nodesOpen&&<section className="ks-node-picker" aria-label={t('sphere.nodes')} onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();setNodesOpen(false);listRef.current?.focus()}}}><label><Search size={16} aria-hidden/><input aria-label={t('sphere.search')} placeholder={t('sphere.search')} value={search} onChange={e=>setSearch(e.target.value)}/></label><ul>{filtered.map(n=><li key={n.id}><button type="button" data-testid="sphere-select" data-node-id={n.id} aria-pressed={selection===n.id} onClick={e=>{if(e.detail===0)keyboardSelection.current=n.id;pick(n.id);setNodesOpen(false)}}>{n.label}{n.provisional&&<span>{t('runtimeDomainProvisional')}</span>}</button></li>)}</ul>{filtered.length===0&&<p>{t('sphere.noNodes')}</p>}</section>}
    {optionsOpen&&<section className="ks-options" aria-label={t('sphere.options')}><h2>{t('sphere.composition')}</h2><div><button type="button" data-testid="sphere-compact" aria-pressed={!loose} onClick={()=>chooseComposition(false)}>{t('sphere.compact')}</button><button type="button" data-testid="sphere-constellation" aria-pressed={loose} onClick={()=>chooseComposition(true)}>{t('sphere.constellation')}</button></div><p>{t('sphere.compositionNote')}</p><h2>{t('sphere.dataset')}</h2><div><button type="button" data-testid="sphere-existing" aria-pressed={!mock} onClick={()=>switchMode(false)}>{t('sphere.existing')}</button><button type="button" data-testid="sphere-mock" aria-pressed={mock} onClick={()=>switchMode(true)}>{t('sphere.mock')}</button></div>{mock&&<label className="ks-density"><input type="checkbox" data-testid="sphere-dense" checked={dense} onChange={e=>{clear();setDense(e.target.checked)}}/>{t('sphere.dense')}</label>}<p>{t('sphere.visualMeaning')}</p><p>{t('sphere.keyboardHelp')}</p><button type="button" onClick={()=>{setOptionsOpen(false);setGovernanceOpen(true)}}>{t('sphere.governance')}</button><Link to="/knowledge?concept=concept.scarcity&explorer=demo">{t('sphere.sourceAsset')}</Link></section>}
    {selected&&<div className="ks-selection" ref={el=>{cardRef.current=el;if(el&&keyboardSelection.current===selected.id){el.querySelector<HTMLButtonElement>('[data-testid="sphere-clear"]')?.focus({preventScroll:true});keyboardSelection.current=null}}} data-testid="sphere-selection" data-node-id={selected.id} onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closeCard()}}}><div className="ks-selection__head"><h2>{selected.label}</h2><button type="button" className="ks-icon" data-testid="sphere-clear" aria-label={t('sphere.close')} onClick={closeCard}><X size={16} aria-hidden/></button></div><p>{mock?t('sphere.mockSelection'):selected.provisional?t('runtimeDomainProvisional'):selected.kind==='domain'?t('sphere.domainSelection'):t('sphere.conceptSelection')}</p><div className="ks-selection__actions"><button type="button" data-testid="sphere-focus" disabled={!glAvailable} onClick={()=>{setFocusId(selected.id);stageRef.current?.focus({preventScroll:true})}}><Focus size={16} aria-hidden/>{t('sphere.focus')}</button><button type="button" data-testid="sphere-detail" onClick={openRecord}>{!mock&&canEnterNode(selected.id)?selected.kind==='domain'?t('sphere.viewConcepts'):t('sphere.readConcept'):t('sphere.details')}</button></div>{detailsOpen&&<div className="ks-detail" data-testid="sphere-detail-body">{mock?<><p>{selected.description}</p><code>{selected.id}</code></>:detail(selected)}</div>}</div>}
    <div className="ks-controls" aria-label={t('sphere.cameraControls')}>{[{action:'left',Icon:ArrowLeft},{action:'right',Icon:ArrowRight},{action:'up',Icon:ArrowUp},{action:'down',Icon:ArrowDown},{action:'in',Icon:Plus},{action:'out',Icon:Minus},{action:'reset',Icon:RotateCcw}].map(({action,Icon})=><button type="button" key={action} className="ks-icon" data-testid={`sphere-camera-${action}`} aria-label={t(`sphere.camera.${action}`)} disabled={!glAvailable} onClick={()=>action==='reset'?reset():move(action as CameraCommand['action'])}><Icon size={17} aria-hidden/></button>)}</div>
    <p className="ks-help">{t('sphere.pointerHelp')}</p>
    {!mock&&nav.level==='galaxy'&&<button type="button" className="ks-back" data-testid="sphere-back" onClick={()=>{clear();setFocusId(null);onBack()}}><ArrowLeft size={16} aria-hidden/>{t('sphere.back')}</button>}
   </main>
   {governanceOpen&&<section className="ks-governance" aria-label={t('sphere.governance')}><div><h2>{t('sphere.governance')}</h2><button type="button" className="ks-icon" aria-label={t('sphere.close')} onClick={()=>setGovernanceOpen(false)}><X size={18} aria-hidden/></button></div>{governance}</section>}
  </div>
 </div>
}
