import { Environment, Lightformer, shaderMaterial } from '@react-three/drei'
import { extend, useFrame, useThree, type ThreeElement } from '@react-three/fiber'
import { useEffect, useMemo } from 'react'
import * as THREE from 'three'
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js'
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js'
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js'
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js'
import type { BoardEngine } from './boardEngine'

/**
 * Stage, light and lens for the 3D board (MAP-3D-002). Presentation only:
 * nothing here reads or changes what is lit — the engine decides that.
 */

/** Procedural studio light: a big soft top box and two cool strips. Gives
 *  the metal parts something to reflect without downloading an HDRI. */
export function StudioLight() {
  return (
    // Reflections do the work; diffuse light from the env is kept low, or
    // the matte board washes out to grey.
    <Environment resolution={256} frames={1} environmentIntensity={0.55}>
      <Lightformer form="rect" intensity={3.2} position={[0, 12, -4]} rotation-x={Math.PI / 2} scale={[22, 12, 1]} />
      <Lightformer form="rect" intensity={1.4} color="#bfe9e2" position={[-16, 6, 6]} rotation-y={Math.PI / 2} scale={[14, 3, 1]} />
      <Lightformer form="rect" intensity={1.0} color="#9fb8ff" position={[16, 5, -6]} rotation-y={-Math.PI / 2} scale={[14, 3, 1]} />
      <Lightformer form="rect" intensity={1.2} position={[0, 4, 18]} scale={[20, 2.5, 1]} />
    </Environment>
  )
}

/** Chips never move, so their shadows are rendered once, not every frame. */
export function StaticShadows() {
  const get = useThree((s) => s.get)
  useEffect(() => {
    const { shadowMap } = get().gl
    shadowMap.autoUpdate = false
    shadowMap.needsUpdate = true
  }, [get])
  return null
}

// ---------------------------------------------------------------- floor

const FloorMaterial = shaderMaterial(
  {
    uBase: new THREE.Color('#070a0b'),
    uDot: new THREE.Color('#162124'),
    uFogFar: 140,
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
    uniform vec3 uBase;
    uniform vec3 uDot;
    uniform float uFogFar;
    varying vec3 vWorld;
    varying float vDepth;
    void main() {
      // A small "+" at every whole unit, anti-aliased in screen space and
      // faded out before it can shimmer in the distance.
      vec2 p = vWorld.xz;
      vec2 f = abs(fract(p + 0.5) - 0.5);
      vec2 w = fwidth(p);
      float armX = (1.0 - smoothstep(w.y * 0.6, w.y * 1.4, f.y)) * (1.0 - smoothstep(0.07, 0.07 + w.x, f.x));
      float armZ = (1.0 - smoothstep(w.x * 0.6, w.x * 1.4, f.x)) * (1.0 - smoothstep(0.07, 0.07 + w.y, f.y));
      // grazing angles stretch the marks into dashes: fade them out there
      float dens = smoothstep(0.22, 0.08, max(w.x, w.y)) * smoothstep(3.0, 1.4, max(w.x, w.y) / max(min(w.x, w.y), 1e-4));
      float d = max(armX, armZ) * dens;
      float fade = 1.0 - smoothstep(uFogFar * 0.35, uFogFar, vDepth);
      gl_FragColor = vec4(mix(uBase, uDot, d * fade), 1.0);
      #include <colorspace_fragment>
    }
  `,
)
extend({ FloorMaterial })
declare module '@react-three/fiber' {
  interface ThreeElements {
    floorMaterial: ThreeElement<typeof FloorMaterial>
  }
}

export function Floor({ y }: { y: number }) {
  return (
    <mesh position={[0, y, 0]} rotation-x={-Math.PI / 2} raycast={() => null}>
      <planeGeometry args={[600, 600]} />
      <floorMaterial />
    </mesh>
  )
}

// ---------------------------------------------------------------- lens

/**
 * Bloom that only catches what is actually lit. The scene renders into a
 * half-float target, so ordinary surfaces stay below 1.0 and never bloom;
 * a lit chip, an active trace, a packet or a status LED is authored above
 * it. OutputPass applies the renderer's tone mapping + sRGB at the end.
 */
export function PostFX() {
  const gl = useThree((s) => s.gl)
  const scene = useThree((s) => s.scene)
  const camera = useThree((s) => s.camera)
  const size = useThree((s) => s.size)
  const composer = useMemo(() => {
    const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 })
    const c = new EffectComposer(gl, target)
    c.addPass(new RenderPass(scene, camera))
    c.addPass(new UnrealBloomPass(new THREE.Vector2(256, 256), 0.7, 0.55, 1.0))
    c.addPass(new OutputPass())
    return c
  }, [gl, scene, camera])
  useEffect(() => {
    composer.setPixelRatio(gl.getPixelRatio())
    composer.setSize(size.width, size.height)
  }, [composer, gl, size])
  useEffect(() => () => composer.dispose(), [composer])
  // Priority 1: this replaces R3F's own render call.
  useFrame((_, dt) => composer.render(dt), 1)
  return null
}

/**
 * The canvas renders on demand. The engine keeps its own clock; this asks
 * three for a frame only while the engine has something lit, so an idle
 * board costs nothing. (Camera flights and orbiting invalidate themselves.)
 */
export function Pump({ engine, enabled = true }: { engine: BoardEngine; enabled?: boolean }) {
  const invalidate = useThree((s) => s.invalidate)
  const size = useThree((s) => s.size)
  useEffect(() => invalidate(), [size, invalidate])
  useEffect(() => {
    if (!enabled) return
    let raf = 0
    let wasLit = false
    const loop = () => {
      const lit = engine.lit
      // one more frame after going dark, so the last fade reaches zero
      if (lit || wasLit) invalidate()
      wasLit = lit
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [engine, invalidate, enabled])
  return null
}
