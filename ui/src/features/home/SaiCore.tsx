import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import './CoreMaterial'
import {
  getCoreParams,
  NUMERIC_PARAM_KEYS,
  type SaiCoreParams,
  type SaiCoreState,
} from './coreStateParams'

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window === 'undefined' ? false : window.matchMedia('(prefers-reduced-motion: reduce)').matches,
  )
  useEffect(() => {
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReduced(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return reduced
}

/** Pause the render loop entirely while the tab is hidden — no invisible GPU work. */
function useDocumentVisible(): boolean {
  const [visible, setVisible] = useState(() => (typeof document === 'undefined' ? true : !document.hidden))
  useEffect(() => {
    const onChange = () => setVisible(!document.hidden)
    document.addEventListener('visibilitychange', onChange)
    return () => document.removeEventListener('visibilitychange', onChange)
  }, [])
  return visible
}

/** Two tilted rings with a few travelling points — the "thinking" field. */
const RINGS = [
  { tilt: [Math.PI / 2.15, 0, 0.42] as const, radius: 1.52, points: [0, 2.3] },
  { tilt: [Math.PI / 1.72, 0.5, -0.3] as const, radius: 1.78, points: [1.1] },
]

function OrbitField({
  params,
  color,
}: {
  params: React.RefObject<SaiCoreParams>
  color: React.RefObject<THREE.Color>
}) {
  const group = useRef<THREE.Group>(null)
  const ringMats = useRef<THREE.MeshBasicMaterial[]>([])
  const pointMats = useRef<THREE.MeshBasicMaterial[]>([])

  useFrame(() => {
    const opacity = params.current.orbitOpacity
    const visible = opacity > 0.01
    if (group.current) group.current.visible = visible
    if (!visible) return
    for (const m of ringMats.current) {
      if (!m) continue
      m.opacity = opacity * 0.22
      m.color.copy(color.current)
    }
    for (const m of pointMats.current) {
      if (!m) continue
      m.opacity = opacity
      m.color.copy(color.current)
    }
  })

  let pointIndex = 0
  return (
    <group ref={group} visible={false}>
      {RINGS.map((ring, ri) => (
        <group key={ri} rotation={ring.tilt as unknown as THREE.Euler}>
          <mesh>
            <torusGeometry args={[ring.radius, 0.0035, 6, 160]} />
            <meshBasicMaterial
              ref={(m) => {
                if (m) ringMats.current[ri] = m
              }}
              transparent
              opacity={0}
              depthWrite={false}
            />
          </mesh>
          {ring.points.map((angle) => {
            const idx = pointIndex++
            return (
              <mesh
                key={angle}
                position={[Math.cos(angle) * ring.radius, Math.sin(angle) * ring.radius, 0]}
              >
                <sphereGeometry args={[0.028, 12, 12]} />
                <meshBasicMaterial
                  ref={(m) => {
                    if (m) pointMats.current[idx] = m
                  }}
                  transparent
                  opacity={0}
                  depthWrite={false}
                />
              </mesh>
            )
          })}
        </group>
      ))}
    </group>
  )
}

function CoreScene({ state, reducedMotion, attentive }: { state: SaiCoreState; reducedMotion: boolean; attentive: boolean }) {
  const invalidate = useThree((s) => s.invalidate)
  const target = useMemo(() => {
    const params = getCoreParams(state)
    return attentive ? { ...params, specular: params.specular + 0.07, innerLight: params.innerLight + 0.025 } : params
  }, [state, attentive])
  useEffect(() => { invalidate() }, [target, reducedMotion, invalidate])
  // Displayed params ease toward the target on every state change — SaiCore
  // never cuts hard between states (Task 04: state -> parameters, smoothly).
  const current = useRef<SaiCoreParams>({ ...target })
  const coreMat = useRef<THREE.ShaderMaterial>(null)
  const halo = useRef<THREE.ShaderMaterial>(null)
  const breathe = useRef<THREE.Group>(null)
  const orbitSpin = useRef<THREE.Group>(null)
  const elapsed = useRef(0)

  const deepColor = useRef(new THREE.Color(target.deep))
  const lightColor = useRef(new THREE.Color(target.light))
  const targetDeep = useMemo(() => new THREE.Color(), [])
  const targetLight = useMemo(() => new THREE.Color(), [])

  useFrame((_, delta) => {
    const dt = Math.min(delta, 0.05)
    const damp = reducedMotion ? 1 : 1 - Math.exp(-dt * 5)
    let settling = false
    for (const key of NUMERIC_PARAM_KEYS) {
      current.current[key] += (target[key] - current.current[key]) * damp
      if (Math.abs(target[key] - current.current[key]) > 0.0005) settling = true
    }
    targetDeep.set(target.deep)
    targetLight.set(target.light)
    deepColor.current.lerp(targetDeep, damp)
    lightColor.current.lerp(targetLight, damp)
    for (const [color, goal] of [[deepColor.current, targetDeep], [lightColor.current, targetLight]]) {
      if (Math.abs(color.r - goal.r) + Math.abs(color.g - goal.g) + Math.abs(color.b - goal.b) > 0.001) settling = true
    }
    if (!reducedMotion && state !== 'idle') elapsed.current += dt
    if (!reducedMotion && settling) invalidate()

    const p = current.current
    if (coreMat.current) {
      const u = coreMat.current.uniforms
      u.uTime.value = elapsed.current
      u.uDeformation.value = p.deformation
      u.uTurbulence.value = p.turbulence
      u.uBreathingSpeed.value = p.breathingSpeed
      u.uEnergy.value = p.energy
      u.uRimIntensity.value = p.rimIntensity
      u.uInnerLight.value = p.innerLight
      u.uSpecular.value = p.specular
      u.uDeep.value = deepColor.current
      u.uLight.value = lightColor.current
    }
    if (halo.current) {
      halo.current.uniforms.uOpacity.value = p.haloOpacity
      halo.current.uniforms.uColor.value = lightColor.current
      halo.current.uniforms.uEdgeColor.value = lightColor.current
    }
    if (breathe.current) {
      // ~6s ambient rhythm at idle, quicker when active.
      const s = 1 + Math.sin(elapsed.current * (0.9 + p.energy * 1.6)) * (0.008 + p.energy * 0.012)
      breathe.current.scale.setScalar(s)
    }
    if (orbitSpin.current) {
      orbitSpin.current.rotation.y = elapsed.current * 0.18
      orbitSpin.current.rotation.z = Math.sin(elapsed.current * 0.12) * 0.08
    }
  })

  return (
    <>
      {/* Halo must stay inside the camera frustum (~4.3 units tall here) or
          its still-visible edge gets hard-clipped at the canvas border. */}
      <mesh position={[0, 0, -0.45]} renderOrder={-1}>
        <planeGeometry args={[4.2, 4.2]} />
        <haloMaterial
          ref={halo}
          uSize={4.2}
          uRadius={1.02}
          transparent
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>

      <group ref={breathe}>
        <mesh>
          <icosahedronGeometry args={[1.05, 8]} />
          <coreMaterial ref={coreMat} transparent depthWrite={false} />
        </mesh>

        <group ref={orbitSpin}>
          <OrbitField params={current} color={lightColor} />
        </group>
      </group>
    </>
  )
}

export function SaiCore({ state, className, attentive = false, enabled = true }: { state: SaiCoreState; className?: string; attentive?: boolean; enabled?: boolean }) {
  const reducedMotion = usePrefersReducedMotion()
  const visible = useDocumentVisible()
  const dpr = useMemo<[number, number]>(() => [1, 1.5], [])

  return (
    <Canvas
      className={className}
      dpr={dpr}
      frameloop={!visible || !enabled ? 'never' : reducedMotion || state === 'idle' ? 'demand' : 'always'}
      camera={{ fov: 38, near: 0.1, far: 50, position: [0, 0, 5.8] }}
      // Colours here are hand-authored for a self-luminous object; ACES would
      // desaturate and crush exactly the glow this depends on.
      gl={{ antialias: true, alpha: true, toneMapping: THREE.NoToneMapping }}
      aria-hidden
    >
      <CoreScene state={state} reducedMotion={reducedMotion} attentive={attentive} />
    </Canvas>
  )
}
