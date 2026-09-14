import { memo } from 'react'
import { Handle, Position, type NodeProps } from '@xyflow/react'
import type { CognitiveNodeData } from '../types'

function SaiCoreNodeComponent({ data, selected }: NodeProps & { data: CognitiveNodeData }) {
  return (
    <div
      className={`sai-node-core ${selected ? 'is-selected' : ''} ${data.activity === 'active' ? 'is-alive' : ''} ${data.activity === 'thinking' ? 'is-thinking' : ''}`}
    >
      <Handle type="target" position={Position.Top} className="sai-handle" />
      <Handle type="source" position={Position.Bottom} className="sai-handle" />
      <Handle type="source" position={Position.Left} className="sai-handle" />
      <Handle type="source" position={Position.Right} className="sai-handle" />
      <div className="sai-node-core__ring sai-node-core__ring--outer" />
      <div className="sai-node-core__ring sai-node-core__ring--inner" />
      <span className="sai-node-core__seam" />
      <div className="sai-node-core__body">
        <span className="sai-node-core__label">{data.label}</span>
        {data.subtitle && <span className="sai-node-core__sub">{data.subtitle}</span>}
      </div>
      <span className="sai-node-core__pulse" />
    </div>
  )
}

export const SaiCoreNode = memo(SaiCoreNodeComponent)
