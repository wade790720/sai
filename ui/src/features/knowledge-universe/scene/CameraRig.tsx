import { OrbitControls } from '@react-three/drei'
import { useFrame, useThree } from '@react-three/fiber'
import { useEffect, useRef } from 'react'
import {
  cameraTransitionMs,
  easeInOut,
  lerp3,
  prefersReducedMotion,
} from '../adapter/camera'

type ControlsHandle = {
  target: { x: number; y: number; z: number; set: (x: number, y: number, z: number) => void }
  update: () => void
}

/**
 * Camera follows semantic scene framing (nav → buildScene → camera).
 * Not a source of truth. Tween is deterministic; reduced-motion → snap.
 */
export function CameraRig({
  position,
  target,
}: {
  position: number[]
  target: number[]
}) {
  // frameloop="demand": the tween must ask for its own frames.
  const { camera, invalidate } = useThree()
  const controlsRef = useRef<ControlsHandle | null>(null)
  const fromPos = useRef(position.slice() as number[])
  const fromTarget = useRef(target.slice() as number[])
  const toPos = useRef(position.slice() as number[])
  const toTarget = useRef(target.slice() as number[])
  const elapsed = useRef(0)
  const duration = useRef(cameraTransitionMs(false))
  const animating = useRef(false)
  const key = `${position.join(',')}|${target.join(',')}`

  useEffect(() => {
    const reduced = prefersReducedMotion()
    duration.current = cameraTransitionMs(reduced)

    const controls = controlsRef.current
    const curPos = camera.position.toArray() as number[]
    const curTarget = controls
      ? ([controls.target.x, controls.target.y, controls.target.z] as number[])
      : fromTarget.current

    fromPos.current = curPos
    fromTarget.current = curTarget
    toPos.current = position.slice()
    toTarget.current = target.slice()
    elapsed.current = 0

    if (duration.current <= 0) {
      camera.position.set(position[0], position[1], position[2])
      if (controls) {
        controls.target.set(target[0], target[1], target[2])
        controls.update()
      } else {
        camera.lookAt(target[0], target[1], target[2])
      }
      animating.current = false
      return
    }

    animating.current = true
    invalidate()
  }, [camera, invalidate, key, position, target])

  useFrame((_, delta) => {
    if (!animating.current) return
    elapsed.current += delta * 1000
    const t = easeInOut(elapsed.current / Math.max(1, duration.current))
    const p = lerp3(fromPos.current, toPos.current, t)
    const tg = lerp3(fromTarget.current, toTarget.current, t)
    camera.position.set(p[0], p[1], p[2])
    const controls = controlsRef.current
    if (controls) {
      controls.target.set(tg[0], tg[1], tg[2])
      controls.update()
    } else {
      camera.lookAt(tg[0], tg[1], tg[2])
    }
    if (t >= 1) animating.current = false
    else invalidate()
  })

  return (
    <OrbitControls
      ref={controlsRef as never}
      makeDefault
      enablePan
      enableZoom
      enableRotate
      maxPolarAngle={Math.PI * 0.49}
      minDistance={4}
      maxDistance={40}
    />
  )
}
