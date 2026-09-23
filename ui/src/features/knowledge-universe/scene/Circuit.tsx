import { Html, Line, shaderMaterial } from '@react-three/drei'
import { extend, useFrame, type ThreeElement } from '@react-three/fiber'
import { useLayoutEffect, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import * as THREE from 'three'
import type { KnowledgeVisualEdge, KnowledgeVisualNode } from '../adapter/types'
import { formatEdgeLabel } from '../../../i18n/formatters'
import {
  ambientCircuit,
  bodyRadius,
  CIRCUIT,
  footprintRadius,
  polylineMidpoint,
  type Floor,
  type KeepOut,
  type V3,
} from './circuitGeometry'
import type { Haze } from './Meshes'

/**
 * WORLD-UI-001 — the Personal World as a cognitive circuit board.
 *
 * Everything in this file is presentation. Bodies (DomainMesh/ConceptMesh)
 * stay where the curated layout and the runtime merge put them; this adds
 * the board they stand over: a graphite substrate, one socket per Domain,
 * one pad per Knowledge node, and the existing relation/placement edges
 * drawn as routed traces on that board. Each layer is its own component so
 * any one can be removed without touching the others.
 *
 * Semantic vs decorative: a CircuitTrace is exactly one scene edge (same id,
 * same count, same weak/dashed vocabulary). AmbientCircuit is decoration —
 * deterministic, low contrast, never raycast, never labelled.
 */

const noRaycast = () => null

const bg = new THREE.Color(CIRCUIT.bg)
function tone(hex: string, fade: number): THREE.Color {
  return new THREE.Color(hex).lerp(bg, fade)
}

// ---- substrate --------------------------------------------------------------

const SubstrateMaterial = shaderMaterial(
  {
    uBg: new THREE.Color(CIRCUIT.bg),
    uBoard: new THREE.Color(CIRCUIT.board),
    uGrid: new THREE.Color(CIRCUIT.grid),
    uAccent: new THREE.Color(CIRCUIT.accent),
    uCenter: new THREE.Vector2(),
    uRadius: 20,
    uFogNear: 8,
    uFogFar: 42,
    uTime: 0,
    uUpdating: 0,
  },
  /* glsl */ `
    varying vec3 vWorld;
    varying float vDepth;
    void main() {
      vec4 w = modelMatrix * vec4(position, 1.0);
      vWorld = w.xyz;
      vec4 mv = viewMatrix * w;
      vDepth = -mv.z;
      gl_Position = projectionMatrix * mv;
    }
  `,
  /* glsl */ `
    uniform vec3 uBg;
    uniform vec3 uBoard;
    uniform vec3 uGrid;
    uniform vec3 uAccent;
    uniform vec2 uCenter;
    uniform float uRadius;
    uniform float uFogNear;
    uniform float uFogFar;
    uniform float uTime;
    uniform float uUpdating;
    varying vec3 vWorld;
    varying float vDepth;

    // 1 on a grid line, 0 elsewhere, anti-aliased in screen space.
    float gridLine(vec2 p, float pitch) {
      vec2 g = abs(fract(p / pitch - 0.5) - 0.5) * pitch;
      vec2 l = 1.0 - smoothstep(vec2(0.0), fwidth(p) * 0.9, g);
      return max(l.x, l.y);
    }

    void main() {
      vec2 p = vWorld.xz - uCenter;
      float d = length(p) / uRadius;
      vec3 col = mix(uBoard, uBg, smoothstep(0.2, 0.95, d));

      // Grid fades out before it gets dense enough to moire.
      float px = 1.0 / max(length(fwidth(p)), 1e-4);
      float minor = gridLine(p, 1.0) * smoothstep(4.0, 10.0, px) * 0.32;
      float major = gridLine(p, 5.0) * smoothstep(0.8, 2.0, px) * 0.7;
      col = mix(col, uGrid, max(minor, major) * (1.0 - smoothstep(0.35, 0.9, d)));

      // World updating: one slow ring moving outward. No overlay, no block.
      float band = exp(-pow((d - fract(uTime * 0.16)) * 16.0, 2.0)) * uUpdating;
      col += uAccent * band * 0.06;

      col = mix(col, uBg, smoothstep(uFogNear, uFogFar, vDepth));
      float dither = (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
      gl_FragColor = vec4(col + dither, 1.0 - smoothstep(0.75, 1.0, d));
      // Tokens are sRGB hex: convert back so the board matches the
      // background colour exactly instead of reading darker than it.
      #include <colorspace_fragment>
    }
  `,
)

export function Substrate({
  floor,
  haze,
  updating,
  reduced,
}: {
  floor: Floor
  haze: Haze
  updating: boolean
  reduced: boolean
}) {
  const mat = useRef<InstanceType<typeof SubstrateMaterial>>(null)
  useFrame((state) => {
    if (mat.current) mat.current.uTime = state.clock.elapsedTime
  })
  return (
    <mesh
      position={[floor.center[0], floor.y, floor.center[1]]}
      rotation={[-Math.PI / 2, 0, 0]}
      raycast={noRaycast}
      renderOrder={-2}
    >
      <circleGeometry args={[floor.radius, 96]} />
      <substrateMaterial
        ref={mat}
        uCenter={new THREE.Vector2(floor.center[0], floor.center[1])}
        uRadius={floor.radius}
        uFogNear={haze.near}
        uFogFar={haze.far}
        uUpdating={updating && !reduced ? 1 : 0}
        transparent
        depthWrite={false}
      />
    </mesh>
  )
}

// ---- ambient (decorative) circuitry ----------------------------------------

export function AmbientCircuit({
  floor,
  density,
  keepOut,
}: {
  floor: Floor
  density: number
  keepOut: KeepOut[]
}) {
  const { lines, dots } = useMemo(() => {
    const a = ambientCircuit('sai.world.board', floor, density, keepOut)
    const lineColors: number[] = []
    for (const f of a.segmentFade) tone(CIRCUIT.ambient, Math.pow(f, 1.4)).toArray(lineColors, lineColors.length)
    const dotColors: number[] = []
    for (const f of a.dotFade) tone(CIRCUIT.ambient, Math.pow(f, 1.4) * 0.8).toArray(dotColors, dotColors.length)
    const lines = new THREE.BufferGeometry()
    lines.setAttribute('position', new THREE.Float32BufferAttribute(a.segments, 3))
    lines.setAttribute('color', new THREE.Float32BufferAttribute(lineColors, 3))
    const dots = new THREE.BufferGeometry()
    dots.setAttribute('position', new THREE.Float32BufferAttribute(a.dots, 3))
    dots.setAttribute('color', new THREE.Float32BufferAttribute(dotColors, 3))
    return { lines, dots }
  }, [floor, density, keepOut])

  return (
    <group renderOrder={-1}>
      <lineSegments geometry={lines} raycast={noRaycast}>
        <lineBasicMaterial vertexColors depthWrite={false} />
      </lineSegments>
      <points geometry={dots} raycast={noRaycast}>
        <pointsMaterial vertexColors size={floor.radius * 0.0065} depthWrite={false} />
      </points>
    </group>
  )
}

// ---- domain sockets ---------------------------------------------------------

const FootprintMaterial = shaderMaterial(
  {
    uColor: new THREE.Color(CIRCUIT.seed),
    uAccent: new THREE.Color(CIRCUIT.accent),
    uBg: new THREE.Color(CIRCUIT.bg),
    uSpan: 1.35,
    uPins: 36,
    uArc: 1,
    uOpen: 0,
    uAlpha: 0.7,
    uGlow: 0,
    uBreath: 0,
    uTime: 0,
    uFogNear: 8,
    uFogFar: 42,
  },
  /* glsl */ `
    varying vec2 vUv;
    varying float vDepth;
    void main() {
      vUv = uv;
      vec4 mv = modelViewMatrix * vec4(position, 1.0);
      vDepth = -mv.z;
      gl_Position = projectionMatrix * mv;
    }
  `,
  /* glsl */ `
    uniform vec3 uColor;
    uniform vec3 uAccent;
    uniform vec3 uBg;
    uniform float uSpan;
    uniform float uPins;
    uniform float uArc;
    uniform float uOpen;
    uniform float uAlpha;
    uniform float uGlow;
    uniform float uBreath;
    uniform float uTime;
    uniform float uFogNear;
    uniform float uFogFar;
    varying vec2 vUv;
    varying float vDepth;

    float band(float x, float center, float halfWidth, float aa) {
      return 1.0 - smoothstep(halfWidth, halfWidth + aa, abs(x - center));
    }

    void main() {
      vec2 p = (vUv - 0.5) * 2.0 * uSpan;   // ring radius == 1
      float r = length(p);
      float a = atan(p.y, p.x) / 6.2831853 + 0.5;
      float aa = fwidth(r) * 1.2;

      // Closed socket: outer ring, inner ring, a pin row, a faint plate.
      // Forming (uOpen = 1): the ring only runs part-way — an open circuit,
      // with a pad at each loose end — and nothing else is drawn yet.
      float arc = mix(1.0, smoothstep(uArc + fwidth(a), uArc, a), uOpen);
      float ring = band(r, 1.0, 0.008, aa) * arc;
      float inner = band(r, 0.88, 0.003, aa) * (1.0 - uOpen);
      // Pin row: small round pads just outside the ring (a connector, not
      // gear teeth). Nearest pad centre on the r = 1.075 circle.
      float cellAng = (floor(a * uPins) + 0.5) / max(uPins, 1.0);
      float ca = (cellAng - 0.5) * 6.2831853;
      float pin = (1.0 - smoothstep(0.016, 0.016 + aa, length(p - 1.075 * vec2(cos(ca), sin(ca)))))
                * step(0.5, uPins) * (1.0 - uOpen);
      float plate = (1.0 - smoothstep(0.86, 0.88, r)) * (1.0 - uOpen);
      vec2 e0 = vec2(-1.0, 0.0);
      float ang1 = (uArc - 0.5) * 6.2831853;
      vec2 e1 = vec2(cos(ang1), sin(ang1));
      float pads = uOpen * max(
        1.0 - smoothstep(0.035, 0.035 + aa, length(p - e0)),
        1.0 - smoothstep(0.035, 0.035 + aa, length(p - e1)));

      float body = clamp(ring + inner * 0.4 + pin * 0.55 + pads + plate * 0.05, 0.0, 1.0);
      float breath = mix(1.0, 0.72 + 0.28 * (0.5 + 0.5 * sin(uTime * 1.0472)), uBreath);
      float halo = exp(-pow((r - 1.0) * 8.0, 2.0)) * uGlow * 0.32 * arc;

      vec3 col = mix(uColor, uAccent, clamp(uGlow * 0.55 + halo, 0.0, 1.0));
      float alpha = body * uAlpha * breath + halo;
      float fog = smoothstep(uFogNear, uFogFar, vDepth);
      col = mix(col, uBg, fog);
      alpha *= 1.0 - fog * 0.7;
      gl_FragColor = vec4(col, alpha);
      #include <colorspace_fragment>
    }
  `,
)

export type SocketState = 'seed' | 'mine' | 'forming'

function socketState(node: KnowledgeVisualNode): SocketState {
  if (node.provisional) return 'forming'
  return node.dynamicDomain ? 'mine' : 'seed'
}

export function Footprint({
  node,
  floor,
  haze,
  selected,
  hovered,
  dimmed,
  reduced,
}: {
  node: KnowledgeVisualNode
  floor: Floor
  haze: Haze
  selected: boolean
  hovered: boolean
  dimmed: boolean
  reduced: boolean
}) {
  const mat = useRef<InstanceType<typeof FootprintMaterial>>(null)
  const state = socketState(node)
  const fr = footprintRadius(node)
  const span = 1.35
  useFrame((s) => {
    if (mat.current) mat.current.uTime = s.clock.elapsedTime
  })
  return (
    <mesh
      position={[node.position[0], floor.y + 0.004, node.position[2]]}
      rotation={[-Math.PI / 2, 0, 0]}
      raycast={noRaycast}
    >
      <planeGeometry args={[fr * span * 2, fr * span * 2]} />
      <footprintMaterial
        ref={mat}
        uColor={new THREE.Color(CIRCUIT[state])}
        uSpan={span}
        uPins={state === 'seed' ? 48 : state === 'mine' ? 24 : 0}
        uOpen={state === 'forming' ? 1 : 0}
        uArc={0.72}
        uAlpha={dimmed ? 0.28 : selected ? 1 : hovered ? 0.92 : state === 'forming' ? 0.62 : 0.72}
        uGlow={selected ? 1 : 0}
        uBreath={state === 'forming' && !reduced ? 1 : 0}
        uFogNear={haze.near}
        uFogFar={haze.far}
        transparent
        depthWrite={false}
      />
    </mesh>
  )
}

// ---- enter cue ---------------------------------------------------------------

/**
 * "There is a level below this one", said without words: two accent rings
 * that keep sinking into the node's socket (a Domain) or pad (Knowledge).
 * Shown only on a hovered/selected node that double-click really enters.
 * Reduced motion: the same two rings, standing still.
 */
export function EntryCue({
  node,
  floor,
  reduced,
}: {
  node: KnowledgeVisualNode
  floor: Floor
  reduced: boolean
}) {
  const domain = node.kind === 'domain'
  const outer = domain ? footprintRadius(node) * 0.8 : (0.1 + node.importance * 0.12) * 3
  const inner = domain ? footprintRadius(node) * 0.3 : (0.1 + node.importance * 0.12) * 1.3
  const group = useRef<THREE.Group>(null)
  useFrame((s) => {
    group.current?.children.forEach((m, i) => {
      const t = reduced ? 0.3 + i * 0.4 : (s.clock.elapsedTime * 0.45 + i * 0.5) % 1
      m.scale.setScalar(outer - (outer - inner) * t)
      ;((m as THREE.Mesh).material as THREE.MeshBasicMaterial).opacity = 0.6 * Math.sin(Math.PI * t)
    })
  })
  // Circle for a Domain socket, square (the pad's own shape) for Knowledge.
  const ring = <ringGeometry args={[0.94, 1, domain ? 64 : 4, 1, domain ? 0 : Math.PI / 4]} />
  return (
    <group
      ref={group}
      position={[node.position[0], floor.y + 0.006, node.position[2]]}
      rotation={[-Math.PI / 2, 0, 0]}
    >
      {[0, 1].map((i) => (
        <mesh key={i} raycast={noRaycast}>
          {ring}
          <meshBasicMaterial color={CIRCUIT.accent} transparent opacity={0} depthWrite={false} />
        </mesh>
      ))}
    </group>
  )
}

// ---- stems + Knowledge pads -------------------------------------------------

function isUnassigned(node: KnowledgeVisualNode): boolean {
  return node.runtime?.placement.method === 'unassigned'
}

function padColor(
  n: KnowledgeVisualNode,
  selectedId: string | null,
  related: Set<string>,
  hoveredId: string | null,
): THREE.Color {
  const base = isUnassigned(n) ? CIRCUIT.padUnassigned : CIRCUIT.pad
  if (n.id === selectedId) return tone(CIRCUIT.accent, 0)
  if (selectedId && !related.has(n.id)) return tone(base, 0.62)
  if (n.id === hoveredId || related.has(n.id)) return tone(CIRCUIT.bridge, 0.1)
  return tone(base, 0)
}

/** One vertical stem per body down to the board, and one pad per Knowledge
 *  node — a Knowledge node gets exactly one pad however many Domains it is
 *  placed in; the placements are traces leaving that pad. Two draws total. */
export function StemsAndPads({
  nodes,
  floor,
  selectedId,
  related,
  hoveredId,
}: {
  nodes: KnowledgeVisualNode[]
  floor: Floor
  selectedId: string | null
  related: Set<string>
  hoveredId: string | null
}) {
  const pads = useMemo(() => nodes.filter((n) => n.kind !== 'domain'), [nodes])

  const stems = useMemo(() => {
    const pos: number[] = []
    const col: number[] = []
    for (const n of nodes) {
      const [x, y, z] = n.position
      pos.push(x, y - bodyRadius(n), z, x, floor.y, z)
      const c = padColor(n, selectedId, related, hoveredId)
      // Stems recede against pads: they carry height, not meaning.
      c.lerp(bg, n.id === selectedId ? 0.25 : 0.45).toArray(col, col.length)
      c.toArray(col, col.length)
    }
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
    g.setAttribute('color', new THREE.Float32BufferAttribute(col, 3))
    return g
  }, [nodes, floor, selectedId, related, hoveredId])

  const inst = useRef<THREE.InstancedMesh>(null)
  const padGeo = useMemo(() => new THREE.CircleGeometry(1, 4, Math.PI / 4), [])
  useLayoutEffect(() => {
    const m = inst.current
    if (!m) return
    const o = new THREE.Object3D()
    pads.forEach((n, i) => {
      const s = 0.1 + n.importance * 0.12
      o.position.set(n.position[0], floor.y + 0.008, n.position[2])
      o.rotation.set(-Math.PI / 2, 0, 0)
      o.scale.set(s, s, s)
      o.updateMatrix()
      m.setMatrixAt(i, o.matrix)
      m.setColorAt(i, padColor(n, selectedId, related, hoveredId))
    })
    m.instanceMatrix.needsUpdate = true
    if (m.instanceColor) m.instanceColor.needsUpdate = true
  }, [pads, floor, selectedId, related, hoveredId])

  return (
    <group>
      <lineSegments geometry={stems} raycast={noRaycast}>
        <lineBasicMaterial vertexColors transparent opacity={0.85} depthWrite={false} />
      </lineSegments>
      {pads.length > 0 && (
        <instancedMesh
          key={pads.length}
          ref={inst}
          args={[padGeo, undefined, pads.length]}
          raycast={noRaycast}
        >
          <meshBasicMaterial transparent opacity={0.9} depthWrite={false} />
        </instancedMesh>
      )}
    </group>
  )
}

// ---- semantic traces --------------------------------------------------------

function routeLength(points: V3[]): number {
  let l = 0
  for (let i = 1; i < points.length; i++) {
    l += Math.hypot(points[i][0] - points[i - 1][0], points[i][2] - points[i - 1][2])
  }
  return l
}

export function CircuitTrace({
  edge,
  route,
  emphasize,
  focused,
  showLabel,
  pulse,
}: {
  edge: KnowledgeVisualEdge
  route: V3[]
  /** Touches the selection, or nothing is selected. */
  emphasize: boolean
  /** Something is selected and this trace is one of its routes. */
  focused: boolean
  showLabel: boolean
  pulse: boolean
}) {
  const { t } = useTranslation('knowledge')
  const isBridge = Boolean(edge.aggregated)
  // Same vocabulary as the old RelationLine: weak = dashed + muted, a cross-
  // domain relation that is not a bridge = dashed. Only the colours and the
  // route changed.
  const dashed = edge.weak || (edge.crossDomain && !isBridge)
  const color = focused ? CIRCUIT.traceOn : edge.weak ? CIRCUIT.weak : isBridge ? CIRCUIT.bridge : CIRCUIT.trace
  const opacity = !emphasize ? 0.14 : focused ? (edge.weak ? 0.7 : 0.95) : edge.weak ? 0.38 : isBridge ? 0.62 : 0.5
  const length = useMemo(() => routeLength(route), [route])
  const pulseRef = useRef<{ material: { dashOffset: number } } | null>(null)
  useFrame((_, dt) => {
    if (pulseRef.current) pulseRef.current.material.dashOffset -= dt * Math.max(2, length * 0.35)
  })
  const mid = polylineMidpoint(route)

  return (
    <group>
      <Line
        points={route}
        color={color}
        transparent
        opacity={opacity}
        dashed={dashed}
        dashSize={edge.weak ? 0.3 : 0.22}
        gapSize={edge.weak ? 0.24 : 0.14}
        lineWidth={focused ? 2 : isBridge ? 1.6 : 1.1}
        depthWrite={false}
        raycast={noRaycast}
      />
      {pulse && (
        <Line
          ref={pulseRef as never}
          points={route}
          color={CIRCUIT.accent}
          transparent
          opacity={0.9}
          dashed
          dashSize={Math.min(1.2, length * 0.18)}
          gapSize={length}
          lineWidth={3}
          depthWrite={false}
          raycast={noRaycast}
        />
      )}
      {showLabel && (
        <Html position={[mid[0], mid[1] + 0.3, mid[2]]} center style={{ pointerEvents: 'none' }}>
          <div className={`ku-edge-label ${edge.weak ? 'is-weak' : ''} ${isBridge ? 'is-bridge' : ''}`}>
            {edge.weak ? '· · · ' : ''}
            {formatEdgeLabel(edge, t)}
            {edge.weak ? ' · · ·' : ''}
          </div>
        </Html>
      )}
    </group>
  )
}

extend({ SubstrateMaterial, FootprintMaterial })

declare module '@react-three/fiber' {
  interface ThreeElements {
    substrateMaterial: ThreeElement<typeof SubstrateMaterial>
    footprintMaterial: ThreeElement<typeof FootprintMaterial>
  }
}
