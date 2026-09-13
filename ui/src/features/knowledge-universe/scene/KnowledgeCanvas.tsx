import { Canvas } from '@react-three/fiber'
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
      aria-hidden
    >
      <color attach="background" args={['#020404']} />
      <ambientLight intensity={0.55} />
      <directionalLight position={[8, 14, 6]} intensity={0.55} />
      <directionalLight position={[-6, 4, -8]} intensity={0.2} />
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
