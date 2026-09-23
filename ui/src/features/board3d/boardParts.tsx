import { RoundedBox } from '@react-three/drei'
import { forwardRef, useLayoutEffect, useMemo, useRef, type RefObject } from 'react'
import * as THREE from 'three'
import { BOARD, CHIPS, PLATE_TOP, TRACES, type ChipDef, type TraceDef } from './boardModel'
import { leadsFor, PASSIVE, passivesFor } from './boardDecor'

/**
 * Procedural parts for the 3D board (MAP-3D-002). Each chip kind gets a
 * recognisable package instead of a plain box, the board gets solder mask,
 * silkscreen, vias and passives. All of it is presentation: the only
 * surfaces that ever light are the ones BoardCanvas drives from the engine
 * (a chip's glass core, a trace's glow ribbon, packets) and the status LED
 * — "LIT = A REAL EVENT PASSED THROUGH IT" (SPEC live_board).
 */

const MAT = {
  mask: '#06100e',
  silk: '#d7e6e2',
  copper: '#1c4a43',
  gold: '#b8995a',
  epoxy: '#161b1d',
  nickel: '#8f9ba1',
  glass: '#0c1a1c',
  fin: '#14191b',
  can: '#aeb8bd',
  capBody: '#5a4935',
  resBody: '#101314',
  lit: '#57d3c4',
} as const

const noRaycast = () => null

// ------------------------------------------------------------------ plate

export function Plate() {
  const silk = useMemo(() => silkscreen(), [])
  const holes = useMemo(
    () =>
      ([
        [-1, -1],
        [1, -1],
        [-1, 1],
        [1, 1],
      ] as const).map(([sx, sz]) => [sx * (BOARD.w / 2 - 0.75), sz * (BOARD.d / 2 - 0.75)] as const),
    [],
  )
  return (
    <group>
      <RoundedBox
        args={[BOARD.w, BOARD.thick, BOARD.d]}
        radius={0.14}
        smoothness={3}
        position={[0, PLATE_TOP - BOARD.thick / 2, 0]}
        receiveShadow
        raycast={noRaycast}
      >
        {/* Solder mask: matte and dark, so the board recedes and the parts
            (and anything the engine lights) carry the picture. A glossy
            clearcoat here turned the whole plate into a grey slab. */}
        <meshStandardMaterial color={MAT.mask} roughness={0.88} metalness={0} envMapIntensity={0.2} />
      </RoundedBox>
      <lineSegments geometry={silk} raycast={noRaycast}>
        <lineBasicMaterial color={MAT.silk} transparent opacity={0.13} depthWrite={false} />
      </lineSegments>
      {holes.map(([x, z]) => (
        <group key={`${x}${z}`} position={[x, PLATE_TOP + 0.003, z]} rotation-x={-Math.PI / 2}>
          <mesh raycast={noRaycast}>
            <ringGeometry args={[0.17, 0.32, 40]} />
            <meshStandardMaterial color={MAT.gold} metalness={1} roughness={0.35} />
          </mesh>
          <mesh position-z={0.001} raycast={noRaycast}>
            <circleGeometry args={[0.17, 32]} />
            <meshBasicMaterial color="#020303" />
          </mesh>
        </group>
      ))}
    </group>
  )
}

/** Corner brackets around every footprint + a board outline, one draw. */
function silkscreen(): THREE.BufferGeometry {
  const y = PLATE_TOP + 0.004
  const pos: number[] = []
  const seg = (x1: number, z1: number, x2: number, z2: number) => pos.push(x1, y, z1, x2, y, z2)
  for (const c of CHIPS) {
    const hx = c.w / 2 + 0.42
    const hz = c.d / 2 + 0.42
    const k = Math.min(0.32, hx * 0.4, hz * 0.4)
    for (const [sx, sz] of [
      [-1, -1],
      [1, -1],
      [-1, 1],
      [1, 1],
    ] as const) {
      const cx = c.x + sx * hx
      const cz = c.z + sz * hz
      seg(cx, cz, cx - sx * k, cz)
      seg(cx, cz, cx, cz - sz * k)
    }
  }
  const bx = BOARD.w / 2 - 0.3
  const bz = BOARD.d / 2 - 0.3
  seg(-bx, -bz, bx, -bz)
  seg(bx, -bz, bx, bz)
  seg(bx, bz, -bx, bz)
  seg(-bx, bz, -bx, -bz)
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
  return g
}

// ------------------------------------------------------------------ traces

const TRACE_W: Record<TraceDef['kind'], number> = { flow: 0.13, bus: 0.09, power: 0.2 }

/** Flat ribbon along a board polyline. Each segment is stretched by half a
 *  width at both ends so right-angle corners fill in cleanly. */
function ribbon(points: [number, number][], width: number, y: number): number[] {
  const out: number[] = []
  const h = width / 2
  for (let i = 1; i < points.length; i++) {
    const [ax, az] = points[i - 1]
    const [bx, bz] = points[i]
    const len = Math.hypot(bx - ax, bz - az) || 1
    const ux = (bx - ax) / len
    const uz = (bz - az) / len
    const px = -uz * h
    const pz = ux * h
    const sx = ax - ux * h
    const sz = az - uz * h
    const ex = bx + ux * h
    const ez = bz + uz * h
    // two triangles, wound counter-clockwise seen from above (+y normal)
    out.push(sx + px, y, sz + pz, ex + px, y, ez + pz, ex - px, y, ez - pz)
    out.push(sx + px, y, sz + pz, ex - px, y, ez - pz, sx - px, y, sz - pz)
  }
  return out
}

function geometry(positions: number[]): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry()
  g.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
  g.computeVertexNormals()
  return g
}

/** Every trace's copper, as one mesh: raised a hair under the mask, dull. */
export function CopperTraces() {
  const geo = useMemo(
    () => geometry(TRACES.flatMap((t) => ribbon(t.points, TRACE_W[t.kind], PLATE_TOP + 0.006))),
    [],
  )
  const vias = useMemo(() => {
    const out: [number, number][] = []
    for (const t of TRACES) for (let i = 1; i < t.points.length - 1; i++) out.push(t.points[i])
    return out
  }, [])
  const ring = useRef<THREE.InstancedMesh>(null)
  const hole = useRef<THREE.InstancedMesh>(null)
  useLayoutEffect(() => {
    const o = new THREE.Object3D()
    vias.forEach(([x, z], i) => {
      o.position.set(x, PLATE_TOP + 0.009, z)
      o.rotation.set(-Math.PI / 2, 0, 0)
      o.updateMatrix()
      ring.current?.setMatrixAt(i, o.matrix)
      o.position.y += 0.001
      o.updateMatrix()
      hole.current?.setMatrixAt(i, o.matrix)
    })
    if (ring.current) ring.current.instanceMatrix.needsUpdate = true
    if (hole.current) hole.current.instanceMatrix.needsUpdate = true
  }, [vias])
  return (
    <group>
      <mesh geometry={geo} receiveShadow raycast={noRaycast}>
        <meshStandardMaterial color={MAT.copper} metalness={0.55} roughness={0.42} />
      </mesh>
      <instancedMesh ref={ring} args={[undefined, undefined, vias.length]} raycast={noRaycast}>
        <ringGeometry args={[0.05, 0.12, 20]} />
        <meshStandardMaterial color={MAT.gold} metalness={1} roughness={0.35} />
      </instancedMesh>
      <instancedMesh ref={hole} args={[undefined, undefined, vias.length]} raycast={noRaycast}>
        <circleGeometry args={[0.05, 16]} />
        <meshBasicMaterial color="#020303" />
      </instancedMesh>
    </group>
  )
}

/** The lit overlay for one trace: HDR teal, additive, drawn only while the
 *  engine says a packet crossed it (BoardCanvas drives `opacity`). */
export const TraceGlow = forwardRef<THREE.Mesh, { def: TraceDef }>(function TraceGlow({ def }, ref) {
  const geo = useMemo(() => geometry(ribbon(def.points, TRACE_W[def.kind] * 1.7, PLATE_TOP + 0.012)), [def])
  const color = useMemo(() => new THREE.Color(MAT.lit).multiplyScalar(3), [])
  return (
    <mesh ref={ref} geometry={geo} visible={false} raycast={noRaycast}>
      <meshBasicMaterial color={color} transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
    </mesh>
  )
})

// ------------------------------------------------------------------ leads + passives

/** Gull-wing leads for every chip on the board: a flat foot on its pad and
 *  a leg angling up into the package. Two instanced draws in total. */
export function Leads() {
  const leads = useMemo(() => CHIPS.flatMap((c) => leadsFor(c).map((l) => ({ ...l, chip: c }))), [])
  const foot = useRef<THREE.InstancedMesh>(null)
  const leg = useRef<THREE.InstancedMesh>(null)
  useLayoutEffect(() => {
    const o = new THREE.Object3D()
    leads.forEach((l, i) => {
      const yaw = Math.atan2(l.nx, l.nz)
      o.rotation.set(0, yaw, 0)
      o.position.set(l.x, PLATE_TOP + 0.02, l.z)
      o.updateMatrix()
      foot.current?.setMatrixAt(i, o.matrix)
      const h = Math.min(0.2, l.chip.h * 0.55)
      o.position.set(l.x - l.nx * 0.13, PLATE_TOP + h / 2, l.z - l.nz * 0.13)
      o.rotation.set(0, yaw, 0)
      o.rotateX(-0.55)
      o.scale.set(1, h / 0.2, 1)
      o.updateMatrix()
      leg.current?.setMatrixAt(i, o.matrix)
      o.scale.set(1, 1, 1)
    })
    if (foot.current) foot.current.instanceMatrix.needsUpdate = true
    if (leg.current) leg.current.instanceMatrix.needsUpdate = true
  }, [leads])
  return (
    <group>
      <instancedMesh ref={foot} args={[undefined, undefined, leads.length]} castShadow raycast={noRaycast}>
        <boxGeometry args={[0.11, 0.035, 0.2]} />
        <meshStandardMaterial color={MAT.gold} metalness={1} roughness={0.3} />
      </instancedMesh>
      <instancedMesh ref={leg} args={[undefined, undefined, leads.length]} castShadow raycast={noRaycast}>
        <boxGeometry args={[0.11, 0.2, 0.035]} />
        <meshStandardMaterial color={MAT.gold} metalness={1} roughness={0.3} />
      </instancedMesh>
    </group>
  )
}

/** Deterministic capacitors / resistors between the chips. Never lit. */
export function Passives() {
  const items = useMemo(() => passivesFor(CHIPS, TRACES, BOARD), [])
  const body = useRef<THREE.InstancedMesh>(null)
  const caps = useRef<THREE.InstancedMesh>(null)
  useLayoutEffect(() => {
    const o = new THREE.Object3D()
    const capBody = new THREE.Color(MAT.capBody)
    const resBody = new THREE.Color(MAT.resBody)
    items.forEach((p, i) => {
      const yaw = p.rot ? Math.PI / 2 : 0
      o.rotation.set(0, yaw, 0)
      o.position.set(p.x, PLATE_TOP + PASSIVE.h / 2, p.z)
      o.updateMatrix()
      body.current?.setMatrixAt(i, o.matrix)
      body.current?.setColorAt(i, p.kind === 'cap' ? capBody : resBody)
      for (const s of [-1, 1]) {
        const off = (PASSIVE.l / 2 - 0.035) * s
        o.position.set(p.x + (p.rot ? 0 : off), PLATE_TOP + PASSIVE.h / 2, p.z + (p.rot ? off : 0))
        o.updateMatrix()
        caps.current?.setMatrixAt(i * 2 + (s > 0 ? 1 : 0), o.matrix)
      }
    })
    if (body.current) {
      body.current.instanceMatrix.needsUpdate = true
      if (body.current.instanceColor) body.current.instanceColor.needsUpdate = true
    }
    if (caps.current) caps.current.instanceMatrix.needsUpdate = true
  }, [items])
  return (
    <group>
      <instancedMesh ref={body} args={[undefined, undefined, items.length]} castShadow raycast={noRaycast}>
        <boxGeometry args={[PASSIVE.l - 0.08, PASSIVE.h, PASSIVE.s]} />
        <meshStandardMaterial roughness={0.7} metalness={0.05} />
      </instancedMesh>
      <instancedMesh ref={caps} args={[undefined, undefined, items.length * 2]} castShadow raycast={noRaycast}>
        <boxGeometry args={[0.07, PASSIVE.h + 0.01, PASSIVE.s + 0.01]} />
        <meshStandardMaterial color={MAT.can} metalness={1} roughness={0.3} />
      </instancedMesh>
    </group>
  )
}

// ------------------------------------------------------------------ packages

type MatRef = RefObject<THREE.MeshStandardMaterial | null>

function Core({ w, d, y, x = 0, z = 0, mat }: { w: number; d: number; y: number; x?: number; z?: number; mat: MatRef }) {
  return (
    <mesh position={[x, y, z]} rotation-x={-Math.PI / 2} raycast={noRaycast}>
      <planeGeometry args={[w, d]} />
      {/* Dark glass at rest (it reflects the studio light); emissive only
          when the engine lights this chip. */}
      <meshStandardMaterial ref={mat} color={MAT.glass} roughness={0.08} metalness={0.65} emissive="#000000" toneMapped={false} />
    </mesh>
  )
}

/**
 * One chip's package, by kind. `coreRef` is the only chip surface the engine
 * lights; `ledRef` is the status LED. Local space: centred on the chip, y from the
 * plate top. Leads are drawn board-wide by <Leads/>.
 */
export function Package({ def, coreRef, ledRef }: { def: ChipDef; coreRef: MatRef; ledRef: MatRef }) {
  const { w, d, h, kind } = def
  const top = PLATE_TOP + h
  const body = (
    <RoundedBox args={[w, h, d]} radius={Math.min(0.07, h * 0.3)} smoothness={3} position={[0, PLATE_TOP + h / 2, 0]} castShadow receiveShadow>
      <meshStandardMaterial color={MAT.epoxy} roughness={0.62} metalness={0.12} />
    </RoundedBox>
  )
  const led = (
    <RoundedBox args={[0.18, 0.05, 0.12]} radius={0.02} smoothness={2} position={[-w / 2 + 0.26, top + 0.025, d / 2 - 0.2]} raycast={noRaycast}>
      <meshStandardMaterial ref={ledRef} color="#111" emissive="#3a403f" emissiveIntensity={0.3} toneMapped={false} />
    </RoundedBox>
  )

  if (kind === 'io') {
    // A connector: a nickel shell whose mouth faces off the board edge.
    const out = def.x > 0 ? 1 : -1
    return (
      <group>
        <RoundedBox args={[w, h * 1.7, d]} radius={0.06} smoothness={3} position={[0, PLATE_TOP + (h * 1.7) / 2, 0]} castShadow receiveShadow>
          <meshStandardMaterial color={MAT.can} metalness={1} roughness={0.24} />
        </RoundedBox>
        <mesh position={[out * (w / 2 + 0.002), PLATE_TOP + (h * 1.7) / 2, 0]} rotation-y={(out * Math.PI) / 2} raycast={noRaycast}>
          <planeGeometry args={[d * 0.78, h * 1.05]} />
          <meshStandardMaterial ref={coreRef} color="#030506" roughness={0.5} emissive="#000000" toneMapped={false} />
        </mesh>
        <mesh position={[-out * 0.05, PLATE_TOP + h * 1.7 + 0.001, 0]} rotation-x={-Math.PI / 2} raycast={noRaycast}>
          <planeGeometry args={[w * 0.5, d * 0.7]} />
          <meshStandardMaterial color="#6f7a80" metalness={1} roughness={0.45} />
        </mesh>
        <RoundedBox args={[0.14, 0.05, 0.12]} radius={0.02} smoothness={2} position={[-out * (w / 2 - 0.2), PLATE_TOP + h * 1.7 + 0.025, d / 2 - 0.2]} raycast={noRaycast}>
          <meshStandardMaterial ref={ledRef} color="#111" emissive="#3a403f" emissiveIntensity={0.3} toneMapped={false} />
        </RoundedBox>
      </group>
    )
  }

  if (kind === 'provider') {
    // A model engine: glass core on the left, a black heatsink on the right.
    const coreW = w * 0.3
    const sinkW = w - coreW - 0.32
    const fins = Math.max(6, Math.round(sinkW / 0.13))
    return (
      <group>
        {body}
        <Core w={coreW} d={d * 0.62} y={top + 0.002} x={-w / 2 + 0.14 + coreW / 2} mat={coreRef} />
        <group position={[w / 2 - 0.14 - sinkW / 2, top, 0]}>
          <mesh position-y={0.02} castShadow raycast={noRaycast}>
            <boxGeometry args={[sinkW, 0.04, d * 0.8]} />
            <meshStandardMaterial color={MAT.fin} metalness={0.8} roughness={0.42} />
          </mesh>
          <Fins count={fins} span={sinkW} depth={d * 0.8} />
        </group>
        {led}
      </group>
    )
  }

  if (kind === 'store') {
    // Flat memory package with a notch and a glass status strip.
    return (
      <group>
        {body}
        <Core w={w * 0.62} d={0.14} y={top + 0.002} z={-d * 0.12} mat={coreRef} />
        <mesh position={[-w / 2 + 0.02, top - 0.005, 0]} rotation-x={-Math.PI / 2} raycast={noRaycast}>
          <circleGeometry args={[0.1, 20, -Math.PI / 2, Math.PI]} />
          <meshBasicMaterial color="#050707" />
        </mesh>
        {led}
      </group>
    )
  }

  if (kind === 'process') {
    // A module: glass core, plus two aluminium capacitor cans.
    return (
      <group>
        {body}
        <Core w={w * 0.4} d={d * 0.6} y={top + 0.002} x={-w * 0.2} mat={coreRef} />
        {[0.18, 0.62].map((f) => (
          <group key={f} position={[w * 0.1 + f * w * 0.45, top, 0]}>
            <mesh position-y={0.2} castShadow raycast={noRaycast}>
              <cylinderGeometry args={[0.2, 0.2, 0.4, 28]} />
              <meshStandardMaterial color={MAT.can} metalness={1} roughness={0.22} />
            </mesh>
            <mesh position-y={0.401} rotation-x={-Math.PI / 2} raycast={noRaycast}>
              <ringGeometry args={[0.04, 0.17, 28]} />
              <meshStandardMaterial color="#9aa4a9" metalness={1} roughness={0.4} />
            </mesh>
          </group>
        ))}
        {led}
      </group>
    )
  }

  // stage: a nickel frame around a glass die window — the "CPU" of a step.
  return (
    <group>
      {body}
      <RoundedBox args={[w * 0.66, 0.05, d * 0.66]} radius={0.02} smoothness={2} position={[0, top + 0.025, 0]} castShadow raycast={noRaycast}>
        <meshStandardMaterial color={MAT.nickel} metalness={1} roughness={0.3} />
      </RoundedBox>
      <Core w={w * 0.46} d={d * 0.44} y={top + 0.052} mat={coreRef} />
      <mesh position={[w / 2 - 0.22, top + 0.001, -d / 2 + 0.22]} rotation-x={-Math.PI / 2} raycast={noRaycast}>
        <circleGeometry args={[0.06, 20]} />
        <meshBasicMaterial color="#040606" />
      </mesh>
      {led}
    </group>
  )
}

function Fins({ count, span, depth }: { count: number; span: number; depth: number }) {
  const ref = useRef<THREE.InstancedMesh>(null)
  useLayoutEffect(() => {
    const o = new THREE.Object3D()
    for (let i = 0; i < count; i++) {
      o.position.set(-span / 2 + ((i + 0.5) * span) / count, 0.16, 0)
      o.updateMatrix()
      ref.current?.setMatrixAt(i, o.matrix)
    }
    if (ref.current) ref.current.instanceMatrix.needsUpdate = true
  }, [count, span])
  return (
    <instancedMesh ref={ref} args={[undefined, undefined, count]} castShadow raycast={noRaycast}>
      <boxGeometry args={[0.035, 0.24, depth]} />
      <meshStandardMaterial color={MAT.fin} metalness={0.85} roughness={0.38} />
    </instancedMesh>
  )
}
