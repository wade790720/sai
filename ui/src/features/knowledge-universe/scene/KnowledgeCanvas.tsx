import { Canvas, useFrame, useThree } from '@react-three/fiber'
import * as THREE from 'three'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { KnowledgeSceneViewModel } from '../adapter/types'
import { prefersReducedMotion } from '../adapter/camera'
import { CameraRig } from './CameraRig'
import { AmbientCircuit, CircuitTrace, EntryCue, Footprint, StemsAndPads, Substrate } from './Circuit'
import { CIRCUIT, floorFor, footprintRadius, traceRoute, type KeepOut } from './circuitGeometry'
import { ConceptMesh, DomainMesh } from './Meshes'

/** The canvas renders on demand (WORLD-UI-001): a still scene costs nothing.
 *  Only a running animation asks for frames, at the lowest rate that reads
 *  smoothly — the forming breath is slow enough for 12 fps. */
function Ticker({ fps }: { fps: number }) {
  const invalidate = useThree((s) => s.invalidate)
  // A resize (e.g. folding the Personal World panel) must repaint too.
  const size = useThree((s) => s.size)
  useEffect(() => invalidate(), [size, invalidate])
  useEffect(() => {
    if (!fps) return
    const id = window.setInterval(() => invalidate(), 1000 / fps)
    return () => window.clearInterval(id)
  }, [fps, invalidate])
  return null
}

/** Labels are DOM (drei Html), so overlap is settled in the DOM: after a
 *  frame has placed them, walk them by priority (selected/hovered first,
 *  then Domains, then Knowledge by importance) and hide any that would sit
 *  on top of one already kept. Hidden labels come back on hover/select, and
 *  every name stays in the scene list beside the canvas. */
export function LabelDeclutter() {
  const gl = useThree((s) => s.gl)
  const pending = useRef(0)
  useEffect(() => () => window.clearTimeout(pending.current), [])
  // Html portals can commit after a demand-rendered scene has become still
  // (notably in side-by-side iframes). Observe their final DOM bounds too.
  useEffect(() => {
    const root = gl.domElement.closest('.ks-stage')
    if (!root) return
    let frame = 0
    const measure = () => {
      frame = 0
      const labels = [...root.querySelectorAll<HTMLElement>('[data-label-priority]')]
        .sort((a,b) => Number(b.dataset.labelPriority)-Number(a.dataset.labelPriority))
      const kept = [...root.querySelectorAll<HTMLElement>('.ks-intro,.ks-browse,.ks-controls')]
        .map(el => el.getBoundingClientRect())
      for (const el of labels) {
        const rect = el.getBoundingClientRect()
        const hit = kept.some(k => rect.left < k.right+2 && rect.right > k.left-2 && rect.top < k.bottom+1 && rect.bottom > k.top-1)
        const next = hit ? 'hidden' : ''
        if (el.style.visibility !== next) el.style.visibility = next
        if (!hit) kept.push(rect)
      }
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(measure) }
    const observer = new MutationObserver(schedule)
    observer.observe(root,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['style','class']})
    const resize = new ResizeObserver(schedule)
    resize.observe(root)
    document.fonts.ready.then(schedule)
    schedule()
    return () => { observer.disconnect();resize.disconnect();cancelAnimationFrame(frame) }
  }, [gl])
  useFrame(() => {
    window.clearTimeout(pending.current)
    // After this frame: drei positions each label in its own useFrame.
    pending.current = window.setTimeout(() => {
      const root = gl.domElement.closest('.ks-stage') ?? gl.domElement.parentElement?.parentElement
      if (!root) return
      const labels = [...root.querySelectorAll<HTMLElement>('[data-label-priority]')].sort(
        (a, b) => Number(b.dataset.labelPriority) - Number(a.dataset.labelPriority),
      )
      const kept: DOMRect[] = root.matches('.ks-stage')
        ? [...root.querySelectorAll<HTMLElement>('.ks-intro, .ks-browse, .ks-controls')].map(el => el.getBoundingClientRect())
        : []
      for (const el of labels) {
        const r = el.getBoundingClientRect()
        const hit = kept.some((k) => r.left < k.right + 2 && r.right > k.left - 2 && r.top < k.bottom + 1 && r.bottom > k.top - 1)
        const next = hit ? 'hidden' : ''
        if (el.style.visibility !== next) el.style.visibility = next
        if (!hit) kept.push(r)
      }
    }, 0)
  })
  return null
}

export function KnowledgeCanvas({
  scene,
  selectedId,
  onSelect,
  onEnter,
  onClear,
  canEnter = () => false,
  updating = false,
  compact = false,
}: {
  scene: KnowledgeSceneViewModel
  selectedId: string | null
  onSelect: (id: string) => void
  onEnter: (id: string) => void
  onClear: () => void
  /** Whether double-click on this id really enters something — only those
   *  nodes get the enter cue (zoom-in cursor + sinking rings). */
  canEnter?: (id: string) => boolean
  /** Personal World is being changed (confirm/reject in flight). */
  updating?: boolean
  compact?: boolean
}) {
  // ponytail: read once per mount; a mid-session OS toggle applies on the next visit.
  const reduced = useMemo(() => prefersReducedMotion(), [])
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  // Hover says what a click will do: zoom-in where double-click goes a level
  // deeper, an ordinary pointer where it only selects.
  const hoverEnters = hoveredId !== null && canEnter(hoveredId)
  useEffect(() => {
    document.body.style.cursor = hoveredId ? (hoverEnters ? 'zoom-in' : 'pointer') : ''
    return () => {
      document.body.style.cursor = ''
    }
  }, [hoveredId, hoverEnters])

  const related = useMemo(() => {
    if (!selectedId) return new Set<string>()
    const set = new Set<string>([selectedId])
    for (const e of scene.edges) {
      if (e.sourceVisualId === selectedId || e.targetVisualId === selectedId) {
        set.add(e.sourceVisualId)
        set.add(e.targetVisualId)
      }
    }
    return set
  }, [scene.edges, selectedId])

  // Haze has to scale with the scene: Universe frames its domains from ~38
  // units out while a galaxy sits at ~13, so one hardcoded range either fogs
  // the domains away entirely or does nothing at all.
  const { haze, floor } = useMemo(() => {
    const [px, py, pz] = scene.camera.position
    const [tx, ty, tz] = scene.camera.target
    const dist = Math.hypot(px - tx, py - ty, pz - tz) || 20
    return {
      haze: { near: dist * 0.55, far: dist * 2.4 },
      floor: floorFor(scene.nodes, scene.camera.target, dist),
    }
  }, [scene.camera, scene.nodes])

  const keepOut = useMemo<KeepOut[]>(
    () =>
      scene.nodes.map((n) => ({
        x: n.position[0],
        z: n.position[2],
        r: n.kind === 'domain' ? footprintRadius(n) * 1.25 : 0.7,
      })),
    [scene.nodes],
  )

  const traces = useMemo(() => {
    const byId = new Map(scene.nodes.map((n) => [n.id, n]))
    return scene.edges.flatMap((edge) => {
      const a = byId.get(edge.sourceVisualId)
      const b = byId.get(edge.targetVisualId)
      return a && b ? [{ edge, route: traceRoute(a, b, floor) }] : []
    })
  }, [scene.nodes, scene.edges, floor])

  const anyForming = scene.nodes.some((n) => n.provisional)
  const anyFocused = Boolean(selectedId) && related.size > 1
  const cueNode = scene.nodes.find(
    (n) => (n.id === hoveredId || n.id === selectedId) && canEnter(n.id) && (n.id === hoveredId || !hoverEnters),
  )
  const fps = reduced
    ? 0
    : anyFocused && !compact
      ? 40
      : cueNode || updating
        ? 30
        : anyForming
          ? 12
          : 0

  return (
    <Canvas
      className={`ku-canvas ${compact ? 'ku-canvas--compact' : ''}`}
      frameloop="demand"
      dpr={compact ? [1, 1.25] : [1, 1.75]}
      camera={{
        fov: compact ? 48 : 42,
        near: 0.1,
        far: 200,
        position: scene.camera.position as [number, number, number],
      }}
      onPointerMissed={onClear}
      // Colours here are authored for self-luminous bodies; ACES would
      // desaturate and crush exactly the rim light this depends on.
      gl={{ antialias: true, alpha: true, toneMapping: THREE.NoToneMapping }}
      aria-hidden
    >
      {/* Lifted near-black, matched to the Concept reading environment, and
          also the colour the shaders' depth haze fades toward. Pure black
          reads as a developer tool. */}
      <color attach="background" args={[CIRCUIT.bg]} />
      {/* Scene fog reaches only the built-in line/pad materials; the raw
          ShaderMaterials carry the same haze in-shader. */}
      <fog attach="fog" args={[CIRCUIT.bg, haze.near, haze.far]} />
      {/* No lights: the bodies are self-luminous raw ShaderMaterials, so an
          ambient + key rig only ever made them look like lit plastic. */}
      <CameraRig position={scene.camera.position} target={scene.camera.target} />
      <Ticker fps={fps} />
      <LabelDeclutter />

      <Substrate floor={floor} haze={haze} updating={updating} reduced={reduced} />
      <AmbientCircuit floor={floor} density={compact ? 0.45 : 1} keepOut={keepOut} />
      {scene.nodes
        .filter((n) => n.kind === 'domain')
        .map((n) => (
          <Footprint
            key={`fp-${n.id}`}
            node={n}
            floor={floor}
            haze={haze}
            selected={selectedId === n.id}
            hovered={hoveredId === n.id}
            dimmed={Boolean(selectedId) && !related.has(n.id)}
            reduced={reduced}
          />
        ))}
      {cueNode && <EntryCue key={cueNode.id} node={cueNode} floor={floor} reduced={reduced} />}
      <StemsAndPads
        nodes={scene.nodes}
        floor={floor}
        selectedId={selectedId}
        related={related}
        hoveredId={hoveredId}
      />

      {traces.map(({ edge, route }) => {
        const touches =
          !selectedId ||
          related.has(edge.sourceVisualId) ||
          related.has(edge.targetVisualId)
        const focused =
          Boolean(selectedId) &&
          (edge.sourceVisualId === selectedId || edge.targetVisualId === selectedId)
        // Prefer not stacking edge labels on top of node labels when focused
        const showLabel = (Boolean(edge.aggregated) && !selectedId) || (focused && !edge.weak)
        return (
          <CircuitTrace
            key={edge.id}
            edge={edge}
            route={route}
            emphasize={touches}
            focused={focused}
            showLabel={showLabel}
            pulse={focused && !reduced && !compact}
          />
        )
      })}

      {scene.nodes.map((node) => {
        const selected = selectedId === node.id
        const isRelated = related.has(node.id)
        const dimmed = Boolean(selectedId) && !selected && !isRelated
        const showLabel =
          !dimmed &&
          (selected ||
            isRelated ||
            !selectedId ||
            node.importance >= 0.85 ||
            scene.nodes.length <= 8)

        if (node.kind === 'domain') {
          return (
            <DomainMesh
              haze={haze}
              key={node.id}
              node={node}
              selected={selected}
              dimmed={dimmed}
              hovered={hoveredId === node.id}
              onSelect={onSelect}
              onEnter={onEnter}
              onHover={setHoveredId}
            />
          )
        }
        return (
          <ConceptMesh
            haze={haze}
            key={node.id}
            node={node}
            selected={selected}
            related={isRelated}
            dimmed={dimmed}
            showLabel={showLabel || hoveredId === node.id}
            hovered={hoveredId === node.id}
            onSelect={onSelect}
            onEnter={onEnter}
            onHover={setHoveredId}
          />
        )
      })}
    </Canvas>
  )
}
