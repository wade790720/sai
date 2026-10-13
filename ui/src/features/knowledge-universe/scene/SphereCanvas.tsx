import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { Html, Line } from '@react-three/drei'
import { Component, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react'
import * as THREE from 'three'
import type { KnowledgeSceneViewModel } from '../adapter/types'
import { CameraRig, type CameraCommand } from './CameraRig'
import { getCoreParams } from '../../home/coreStateParams'
import './NodeMaterial'
import { LabelDeclutter } from './KnowledgeCanvas'
import { fitCameraDistance } from '../adapter/camera'

class CanvasBoundary extends Component<{children:ReactNode;fallback:ReactNode},{failed:boolean}> {
 state={failed:false}
 static getDerivedStateFromError(){return {failed:true}}
 render(){return this.state.failed?this.props.fallback:this.props.children}
}

function Anchor({scene,selectedId,cardRef}:{scene:KnowledgeSceneViewModel;selectedId:string|null;cardRef:RefObject<HTMLDivElement|null>}) {
 const {camera,size,gl}=useThree()
 const canvasRef=useRef<HTMLCanvasElement|null>(null)
 useEffect(()=>{canvasRef.current=gl.domElement},[gl])
 const point=useMemo(()=>new THREE.Vector3(),[])
 useFrame(()=>{
  const node=scene.nodes.find(n=>n.id===selectedId),card=cardRef.current
  if(node&&card){
   point.set(node.position[0]+.7,node.position[1]-.25,node.position[2]).project(camera)
   const stage=gl.domElement.closest('.ks-stage')?.getBoundingClientRect(),box=gl.domElement.getBoundingClientRect()
   const top=box.top-(stage?.top??box.top),left=box.left-(stage?.left??box.left)
   card.style.setProperty('--ks-anchor-x',`${Math.max(16,Math.min((stage?.width??size.width)-336,(point.x+1)*size.width/2+left))}px`)
   card.style.setProperty('--ks-anchor-y',`${Math.max(top,Math.min((stage?.height??size.height)-260,(1-point.y)*size.height/2+top))}px`)
  }
  // Presentation-only camera evidence. No Runtime state or application API.
  const canvas=canvasRef.current
  if(canvas){
   canvas.dataset.camera=camera.position.toArray().map(n=>n.toFixed(3)).join(',')
   canvas.dataset.spheres=String(scene.nodes.length)
   canvas.dataset.nodes=JSON.stringify(scene.nodes.map(n=>{const p=new THREE.Vector3(...n.position).project(camera);return{id:n.id,x:(p.x+1)*size.width/2,y:(1-p.y)*size.height/2}}))
  }
 })
 return null
}

function ResponsiveHaze({materials}:{materials:RefObject<Map<string,THREE.ShaderMaterial>>}){
 const {camera}=useThree()
 const controls=useThree(s=>s.controls) as unknown as {target?:THREE.Vector3}|null
 const origin=useMemo(()=>new THREE.Vector3(),[])
 useFrame(()=>{
  const distance=Math.max(4,camera.position.distanceTo(controls?.target??origin))
  for(const material of materials.current.values()){
   material.uniforms.uFogNear.value=distance*.95
   material.uniforms.uFogFar.value=distance*3
  }
 })
 return null
}

function SpatialCamera({scene,focusId,command}:{scene:KnowledgeSceneViewModel;focusId:string|null;command?:CameraCommand}){
 const {size}=useThree()
 const framing=useMemo(()=>{
  const focus=scene.nodes.find(n=>n.id===focusId)
  if(focus)return {target:focus.position,position:[focus.position[0]+2.7,focus.position[1]+1.6,focus.position[2]+6.8]}
  const distance=(fitCameraDistance(scene.nodes.map(n=>({position:n.position,radius:.5})),scene.camera.target,42,1.08)??15)/Math.min(1,size.width/size.height)
  return {target:scene.camera.target,position:[0,1,Math.max(15,distance)]}
 },[scene,focusId,size.width,size.height])
 return <CameraRig position={framing.position} target={framing.target} fullOrbit command={command}/>
}

export function SphereCanvas({scene,selectedId,focusId,onSelect,onDoubleSelect,command,cardRef,compact,fallback}:{scene:KnowledgeSceneViewModel;selectedId:string|null;focusId:string|null;onSelect:(id:string)=>void;onDoubleSelect:(id:string)=>void;command?:CameraCommand;cardRef:RefObject<HTMLDivElement|null>;compact:boolean;fallback:ReactNode}){
 const [hovered,setHovered]=useState<string|null>(null)
 const [visible,setVisible]=useState(!document.hidden)
 const materials=useRef(new Map<string,THREE.ShaderMaterial>())
 const colors=useMemo(()=>{
  const css=getComputedStyle(document.querySelector('.sai-knowledge-space')??document.documentElement)
  return {bg:new THREE.Color(css.getPropertyValue('--sai-bg').trim()),light:new THREE.Color(getCoreParams('idle').light),deep:new THREE.Color(getCoreParams('idle').deep),focus:new THREE.Color(css.getPropertyValue('--sai-sem-cognition-soft').trim())}
 },[])
 useEffect(()=>{const update=()=>setVisible(!document.hidden);document.addEventListener('visibilitychange',update);return()=>document.removeEventListener('visibilitychange',update)},[])
 const camera=useMemo(()=>{
  const focus=scene.nodes.find(n=>n.id===focusId)
  const target=focus?focus.position:scene.camera.target
  return {target,position:focus?[target[0]+2.7,target[1]+1.6,target[2]+6.8]:scene.camera.position}
 },[scene,focusId])
 const related=useMemo(()=>{
  const set=new Set<string>();if(selectedId)set.add(selectedId)
  for(const e of scene.edges)if(e.sourceVisualId===selectedId||e.targetVisualId===selectedId){set.add(e.sourceVisualId);set.add(e.targetVisualId)}
  return set
 },[scene.edges,selectedId])
 const distance=Math.hypot(...scene.camera.position.map((n,i)=>n-scene.camera.target[i]))
 return <CanvasBoundary fallback={fallback}>
  <Canvas aria-hidden data-testid="sphere-canvas" frameloop={visible?'demand':'never'} dpr={compact?[1,1.25]:[1,1.5]} camera={{fov:42,position:camera.position as [number,number,number],near:.1,far:200}} gl={{alpha:true,antialias:true,toneMapping:THREE.NoToneMapping}} fallback={fallback}>
   <SpatialCamera scene={scene} focusId={focusId} command={command}/>
   <Anchor scene={scene} selectedId={selectedId} cardRef={cardRef}/>
   <ResponsiveHaze materials={materials}/>
   <LabelDeclutter/>
   {scene.edges.map(e=>{
    const a=scene.nodes.find(n=>n.id===e.sourceVisualId),b=scene.nodes.find(n=>n.id===e.targetVisualId)
    if(!a||!b)return null
    const active=selectedId===a.id||selectedId===b.id
    return <Line key={e.id} points={[a.position as [number,number,number],b.position as [number,number,number]]} color={active?colors.focus:colors.light} transparent opacity={active?.44:selectedId?.06:.24} lineWidth={active?1:.65} depthWrite={false} dashed={e.weak&&!e.aggregated} dashSize={.12} gapSize={.12}/>
   })}
   {scene.nodes.map((node,i)=>{
    const selected=selectedId===node.id,hover=hovered===node.id,dim=Boolean(selectedId)&&!related.has(node.id)
    const radius=node.kind==='domain'?.5:i===0?.36:.2+node.importance*.1
    const label=selected||hover||(!selectedId&&(scene.nodes.length<=20||node.kind==='domain'))
    return <group key={node.id} position={node.position as [number,number,number]}>
     <mesh onPointerOver={e=>{e.stopPropagation();setHovered(node.id)}} onPointerOut={()=>setHovered(null)} onClick={e=>{e.stopPropagation();if(e.delta<5)onSelect(node.id)}} onDoubleClick={e=>{e.stopPropagation();onDoubleSelect(node.id)}}>
      <sphereGeometry args={[radius,32,24]}/>
      <nodeMaterial ref={m=>{if(m)materials.current.set(node.id,m);else materials.current.delete(node.id)}} uDeep={colors.deep} uLight={selected||hover?colors.focus:colors.light} uFog={colors.bg} uEnergy={.2} uRim={selected?.76:hover?.65:.46} uPresence={dim?.3:node.provisional?.5:1} uFogNear={distance*.95} uFogFar={distance*3} transparent depthWrite={false}/>
     </mesh>
     {selected&&<mesh scale={1.09}><sphereGeometry args={[radius,24,16]}/><nodeGlowMaterial uLight={colors.focus} uStrength={.15} transparent depthWrite={false} side={THREE.BackSide} blending={THREE.AdditiveBlending}/></mesh>}
     {label&&<Html position={[0,-radius-.15,0]} center style={{pointerEvents:'none'}} zIndexRange={[2,0]}><span data-label-priority={selected||hover?10:node.importance} className={`ks-node-label ${selected?'is-selected':''}`}>{node.label}</span></Html>}
    </group>
   })}
  </Canvas>
 </CanvasBoundary>
}
