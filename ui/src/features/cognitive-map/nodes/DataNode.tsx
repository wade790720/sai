import { memo } from 'react'
import { Handle, Position, type NodeProps } from '@xyflow/react'
import type { CognitiveNodeData } from '../types'

function DataNodeComponent({ data, selected }: NodeProps & { data: CognitiveNodeData }) {
  return (
    <div className={`sai-node-data ${selected ? 'is-selected' : ''}`}>
      <Handle type="target" position={Position.Top} className="sai-handle" />
      <Handle type="source" position={Position.Bottom} className="sai-handle" />
      <span className={`sai-node-data__dot accent-${data.accent ?? 'system'}`} />
      <span className="sai-node-data__label">{data.label}</span>
      {typeof data.meta?.count === 'number' && (
        <span className="sai-node-data__meta">{data.meta.count}</span>
      )}
    </div>
  )
}

export const DataNode = memo(DataNodeComponent)
