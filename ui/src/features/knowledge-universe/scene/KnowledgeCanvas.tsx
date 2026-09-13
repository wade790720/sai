import { Canvas, useThree } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { useEffect, useMemo } from 'react'
import type { KnowledgeSceneViewModel } from '../adapter/types'
import { ConceptMesh, DomainMesh, RelationLine } from './Meshes'

function CameraRig({
  position,
  target,
}: {
  position: number[]
  target: number[]
}) {
  const { camera } = useThree()
  useEffect(() => {
    camera.position.set(position[0], position[1], position[2])
    camera.lookAt(target[0], target[1], target[2])
  }, [camera, position, target])
  return (
    <OrbitControls
      makeDefault
      enablePan
      enableZoom
      target={[target[0], target[1], target[2]]}
      maxPolarAngle={Math.PI * 0.49}
      minDistance={4}
      maxDistance={40}
    />
  )
}

export function KnowledgeCanvas({
  scene,
  selectedId,
  onSelect,
  onEnter,
  onClear,
}: {
  scene: KnowledgeSceneViewModel
  selectedId: string | null
  onSelect: (id: string) => void
  onEnter: (id: string) => void
  onClear: () => void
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
      className="ku-canvas"
      dpr={[1, 1.75]}
      camera={{ fov: 42, near: 0.1, far: 200, position: scene.camera.position as [number, number, number] }}
      onPointerMissed={onClear}
    >
      <color attach="background" args={['#020404']} />
      <ambientLight intensity={0.55} />
      <directionalLight position={[8, 14, 6]} intensity={0.55} />
      <directionalLight position={[-6, 4, -8]} intensity={0.2} />
      <CameraRig position={scene.camera.position} target={scene.camera.target} />

      {scene.edges.map((edge) => (
        <RelationLine
          key={edge.id}
          edge={edge}
          nodes={scene.nodes}
          emphasize={!selectedId || related.has(edge.sourceVisualId) || related.has(edge.targetVisualId)}
        />
      ))}

      {scene.nodes.map((node) => {
        const selected = selectedId === node.id
        const isRelated = related.has(node.id)
        const dimmed = Boolean(selectedId) && !selected && !isRelated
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
            onSelect={onSelect}
            onEnter={onEnter}
          />
        )
      })}
    </Canvas>
  )
}
