import { motion } from 'framer-motion'
import { useEffect, useState } from 'react'

export function AnimatedLoop({ stages }: { stages: string[] }) {
  const [playing, setPlaying] = useState(false)
  const [idx, setIdx] = useState(0)

  useEffect(() => {
    if (!playing || stages.length === 0) return
    const t = window.setInterval(() => {
      setIdx((i) => (i + 1) % stages.length)
    }, 900)
    return () => window.clearInterval(t)
  }, [playing, stages.length])

  return (
    <div className="docs-loop">
      <div className="docs-loop__controls">
        <button type="button" onClick={() => setPlaying((p) => !p)}>
          {playing ? '❚❚ Pause' : '▶ Play'}
        </button>
        <span>Cognitive loop · calm demo</span>
      </div>
      <ol className="docs-loop__list">
        {stages.map((stage, i) => {
          const active = i === idx
          const done = playing && i < idx
          return (
            <li key={stage} className={active ? 'is-active' : done ? 'is-done' : ''}>
              <motion.span
                animate={{ opacity: active ? 1 : done ? 0.7 : 0.35, scale: active ? 1 : 0.98 }}
                transition={{ duration: 0.25 }}
              >
                {done ? '✓' : active ? '●' : '○'} {stage.replaceAll('_', ' ')}
              </motion.span>
              {i < stages.length - 1 && <div className="docs-loop__arrow">↓</div>}
            </li>
          )
        })}
      </ol>
    </div>
  )
}
