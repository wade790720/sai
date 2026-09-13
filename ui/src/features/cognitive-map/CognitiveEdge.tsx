import { memo } from 'react'
import {
  BaseEdge,
  getBezierPath,
  type EdgeProps,
} from '@xyflow/react'
import type { CognitiveEdgeData } from './types'

function CognitiveEdgeComponent({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  style,
}: EdgeProps & { data?: CognitiveEdgeData }) {
  const [path] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
    curvature: 0.18,
  })

  const state = data?.state ?? 'inactive'
  const flow = Boolean(data?.flow && state !== 'inactive')

  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        style={{
          ...style,
          stroke:
            state === 'active'
              ? 'rgba(143,170,165,0.72)'
              : state === 'related'
                ? 'rgba(169,188,184,0.55)'
                : state === 'critical'
                  ? 'rgba(168,137,141,0.65)'
                  : 'rgba(227,232,235,0.12)',
          strokeWidth: state === 'active' || state === 'related' ? 1.25 : 1,
        }}
      />
      {flow && (
        <circle r="2.2" fill="rgba(169,188,184,0.9)">
          <animateMotion dur="3.8s" repeatCount="indefinite" path={path} />
        </circle>
      )}
    </>
  )
}

export const CognitiveEdge = memo(CognitiveEdgeComponent)
