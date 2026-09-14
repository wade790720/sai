import { memo } from 'react'
import { BaseEdge, type EdgeProps } from '@xyflow/react'
import type { CognitiveEdgeData } from './types'

/** Deterministic per-edge sign/strength so sibling fan-outs bow apart instead of stacking identically. */
function edgeSeed(id: string) {
  let h = 0
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0
  return h
}

/** Distance-proportional organic arc — replaces fixed-curvature bezier so nearby fan-outs
 *  don't all bow by the same amount and cross each other. No handle-id plumbing needed. */
function organicPath(sourceX: number, sourceY: number, targetX: number, targetY: number, seed: number) {
  const dx = targetX - sourceX
  const dy = targetY - sourceY
  const dist = Math.hypot(dx, dy) || 1
  const px = -dy / dist
  const py = dx / dist
  const sign = seed % 2 === 0 ? 1 : -1
  const strength = 0.12 + ((seed >> 4) % 5) * 0.025
  const bow = Math.min(46, dist * strength) * sign
  const c1x = sourceX + dx * 0.28 + px * bow
  const c1y = sourceY + dy * 0.28 + py * bow
  const c2x = sourceX + dx * 0.72 + px * bow
  const c2y = sourceY + dy * 0.72 + py * bow
  return `M ${sourceX},${sourceY} C ${c1x},${c1y} ${c2x},${c2y} ${targetX},${targetY}`
}

function CognitiveEdgeComponent({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  data,
  style,
}: EdgeProps & { data?: CognitiveEdgeData }) {
  const path = organicPath(sourceX, sourceY, targetX, targetY, edgeSeed(id))

  const state = data?.state ?? 'inactive'
  const flow = Boolean(data?.flow && state !== 'inactive')
  const tier = data?.tier ?? 2
  const active = state === 'active' || state === 'related'
  const baseWidth = tier === 1 ? 1.6 : 0.9
  const activeWidth = tier === 1 ? 2.1 : 1.3

  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        style={{
          ...style,
          stroke:
            state === 'active'
              ? 'rgba(124,147,255,0.7)'
              : state === 'related'
                ? 'rgba(87,211,196,0.5)'
                : state === 'critical'
                  ? 'rgba(168,137,141,0.65)'
                  : tier === 1
                    ? 'rgba(227,232,235,0.16)'
                    : 'rgba(227,232,235,0.07)',
          strokeWidth: active ? activeWidth : baseWidth,
        }}
      />
      {flow && (
        <>
          <circle r="5" fill="rgba(124,147,255,0.3)" style={{ filter: 'blur(2px)' }}>
            <animateMotion dur="3.8s" repeatCount="indefinite" path={path} />
          </circle>
          <circle r="2" fill="#c7d3ff">
            <animateMotion dur="3.8s" repeatCount="indefinite" path={path} />
          </circle>
        </>
      )}
    </>
  )
}

export const CognitiveEdge = memo(CognitiveEdgeComponent)
