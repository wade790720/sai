import { Canvas } from '@react-three/fiber'
import * as THREE from 'three'
import { useMemo } from 'react'
import type { KnowledgeSceneViewModel } from '../adapter/types'
import { CameraRig } from './CameraRig'
import { ConceptMesh, DomainMesh, RelationLine } from './Meshes'

export function KnowledgeCanvas({
  scene,
  selectedId,
  onSelect,
  onEnter,
  onClear,
  compact = false,
}: {
  scene: KnowledgeSceneViewModel
  selectedId: string | null
  onSelect: (id: string) => void
  onEnter: (id: string) => void
  onClear: () => void
  compact?: boolean
}) {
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
  const haze = useMemo(() => {
    const [px, py, pz] = scene.camera.position
    const [tx, ty, tz] = scene.camera.target
    const dist = Math.hypot(px - tx, py - ty, pz - tz) || 20
    return { near: dist * 0.55, far: dist * 2.4 }
  }, [scene.camera])

  return (
    <Canvas
      className={`ku-canvas ${compact ? 'ku-canvas--compact' : ''}`}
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
      <color attach="background" args={['#0b0d0e']} />
      {/* No lights: the bodies are self-luminous raw ShaderMaterials, so an
          ambient + key rig only ever made them look like lit plastic. */}
      <CameraRig position={scene.camera.position} target={scene.camera.target} />

      {scene.edges.map((edge) => {
        const touches =
          !selectedId ||
          related.has(edge.sourceVisualId) ||
          related.has(edge.targetVisualId)
        // Prefer not stacking edge labels on top of node labels when focused
        const showLabel =
          (Boolean(edge.aggregated) && !selectedId) ||
          (Boolean(selectedId) &&
            touches &&
            (edge.sourceVisualId === selectedId || edge.targetVisualId === selectedId) &&
            !edge.weak)
        return (
          <RelationLine
            key={edge.id}
            edge={edge}
            nodes={scene.nodes}
            emphasize={touches}
            showLabel={showLabel}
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
              onSelect={onSelect}
              onEnter={onEnter}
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
            showLabel={showLabel}
            onSelect={onSelect}
            onEnter={onEnter}
          />
        )
      })}
    </Canvas>
  )
}
