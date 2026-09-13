import { memo } from 'react'
import { Handle, Position, type NodeProps } from '@xyflow/react'
import type { CognitiveNodeData } from '../types'

function UniverseNodeComponent({ data, selected }: NodeProps & { data: CognitiveNodeData }) {
  return (
    <div
      className={`sai-node-universe ${selected ? 'is-selected' : ''} ${
        data.activity === 'active' ? 'is-active' : ''
      }`}
    >
      <Handle type="target" position={Position.Top} className="sai-handle" />
      <Handle type="source" position={Position.Bottom} className="sai-handle" />
      <Handle type="target" position={Position.Left} className="sai-handle" />
      <Handle type="source" position={Position.Right} className="sai-handle" />
      <span className="sai-node-universe__label">{data.label}</span>
      {data.subtitle && <span className="sai-node-universe__badge">{data.subtitle}</span>}
      {data.activity === 'active' && <span className="sai-node-universe__signal" />}
    </div>
  )
}

export const UniverseNode = memo(UniverseNodeComponent)
