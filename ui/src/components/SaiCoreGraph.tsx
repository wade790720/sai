import { motion } from 'framer-motion'
import type { CoreNodeId, UniverseId } from '../types/sai'

interface SaiCoreGraphProps {
  activeUniverse: UniverseId
  selectedNode: CoreNodeId
  onSelect: (id: CoreNodeId) => void
}

const NODES: { id: CoreNodeId; label: string; x: number; y: number }[] = [
  { id: 'perception', label: 'Perception', x: 150, y: 28 },
  { id: 'memory', label: 'Memory', x: 255, y: 78 },
  { id: 'models', label: 'Models', x: 270, y: 150 },
  { id: 'coding', label: 'Coding', x: 230, y: 220 },
  { id: 'lol', label: 'LOL', x: 70, y: 220 },
  { id: 'marketing', label: 'Marketing', x: 28, y: 150 },
  { id: 'general', label: 'General', x: 45, y: 78 },
]

const CORE = { x: 150, y: 130 }

export function SaiCoreGraph({ activeUniverse, selectedNode, onSelect }: SaiCoreGraphProps) {
  return (
    <div className="relative overflow-hidden rounded-sm border border-sai-border bg-sai-surface-2">
      <div className="absolute left-3 top-2 font-mono text-[11px] uppercase tracking-[0.16em] text-sai-muted">
        Sai Core Network · Demo
      </div>
      <svg viewBox="0 0 300 250" className="mx-auto block h-[220px] w-full max-w-[440px]">
        <defs>
          <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#94AAA5" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#94AAA5" stopOpacity="0" />
          </radialGradient>
        </defs>

        <motion.circle
          cx={CORE.x}
          cy={CORE.y}
          r={36}
          fill="url(#coreGlow)"
          animate={{ opacity: [0.35, 0.7, 0.35] }}
          transition={{ duration: 4, repeat: Infinity, ease: 'easeInOut' }}
        />

        {NODES.map((node) => {
          const active = node.id === activeUniverse
          const selected = node.id === selectedNode
          return (
            <g key={node.id}>
              <line
                x1={CORE.x}
                y1={CORE.y}
                x2={node.x}
                y2={node.y}
                stroke={active ? 'rgba(148,170,165,0.45)' : 'rgba(255,255,255,0.08)'}
                strokeWidth={active ? 1.1 : 0.7}
              />
              <motion.circle
                cx={node.x}
                cy={node.y}
                r={selected || active ? 5.5 : 4}
                fill={active ? '#94AAA5' : selected ? '#9CA3A3' : '#4A5452'}
                animate={active ? { opacity: [0.7, 1, 0.7] } : { opacity: 1 }}
                transition={
                  active
                    ? { duration: 3.2, repeat: Infinity, ease: 'easeInOut' }
                    : { duration: 0.25 }
                }
                className="cursor-pointer"
                onClick={() => onSelect(node.id)}
              />
              <text
                x={node.x}
                y={node.y + 15}
                textAnchor="middle"
                className="cursor-pointer select-none"
                fill={active ? '#E3E8EB' : '#B6BFBF'}
                fontSize="10"
                fontFamily="Inter, sans-serif"
                onClick={() => onSelect(node.id)}
              >
                {node.label}
              </text>
            </g>
          )
        })}

        <motion.circle
          cx={CORE.x}
          cy={CORE.y}
          r={selectedNode === 'core' ? 11 : 10}
          fill="#080A0A"
          stroke="#94AAA5"
          strokeWidth="1.2"
          className="cursor-pointer"
          onClick={() => onSelect('core')}
          animate={{ scale: [1, 1.04, 1] }}
          transition={{ duration: 4.5, repeat: Infinity, ease: 'easeInOut' }}
          style={{ transformOrigin: `${CORE.x}px ${CORE.y}px` }}
        />
        <text
          x={CORE.x}
          y={CORE.y + 3}
          textAnchor="middle"
          fill="#E3E8EB"
          fontSize="8"
          fontFamily="JetBrains Mono, monospace"
          className="pointer-events-none select-none"
          letterSpacing="0.08em"
        >
          SAI CORE
        </text>
      </svg>
    </div>
  )
}
