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
              ? 'rgba(124,147,255,0.7)'
              : state === 'related'
                ? 'rgba(87,211,196,0.5)'
                : state === 'critical'
                  ? 'rgba(168,137,141,0.65)'
                  : 'rgba(227,232,235,0.1)',
          strokeWidth: state === 'active' || state === 'related' ? 1.25 : 1,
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
