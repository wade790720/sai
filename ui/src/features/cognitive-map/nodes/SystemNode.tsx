import { memo } from 'react'
import { Handle, Position, type NodeProps } from '@xyflow/react'
import type { CognitiveNodeData } from '../types'

function SystemNodeComponent({ data, selected }: NodeProps & { data: CognitiveNodeData }) {
  return (
    <div
      className={`sai-node-system accent-${data.accent ?? 'system'} ${selected ? 'is-selected' : ''} ${
        data.activity === 'active' ? 'is-active' : ''
      }`}
    >
      <Handle type="target" position={Position.Top} className="sai-handle" />
      <Handle type="source" position={Position.Bottom} className="sai-handle" />
      <Handle type="target" position={Position.Left} className="sai-handle" />
      <Handle type="source" position={Position.Right} className="sai-handle" />
      <span className="sai-node-system__dot" />
      <div className="sai-node-system__text">
        <span className="sai-node-system__label">{data.label}</span>
        {data.subtitle && <span className="sai-node-system__sub">{data.subtitle}</span>}
      </div>
    </div>
  )
}

export const SystemNode = memo(SystemNodeComponent)
