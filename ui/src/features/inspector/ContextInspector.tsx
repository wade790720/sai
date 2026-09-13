import { AnimatePresence, motion } from 'motion/react'
import { fadeSlide } from '../../design/motion'
import type { InspectorModel } from '../cognitive-map/types'

interface ContextInspectorProps {
  open: boolean
  model: InspectorModel | null
  demo?: boolean
}

export function ContextInspector({ open, model, demo = true }: ContextInspectorProps) {
  return (
    <AnimatePresence>
      {open && model && (
        <motion.aside
          className="sai-inspector"
          {...fadeSlide}
          aria-label="Context inspector"
        >
          <div className="sai-inspector__head">
            <h2>{model.title}</h2>
            {demo && <span className="sai-chip">Demo</span>}
          </div>
          {model.subtitle && <p className="sai-inspector__sub">{model.subtitle}</p>}
          <dl className="sai-inspector__rows">
            {model.rows.map((row) => (
              <div key={row.label} className="sai-inspector__row">
                <dt>{row.label}</dt>
                <dd>{row.value}</dd>
              </div>
            ))}
          </dl>
          {model.sections?.map((sec) => (
            <div key={sec.title} className="sai-inspector__section">
              <h3>{sec.title}</h3>
              <ul>
                {sec.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          ))}
        </motion.aside>
      )}
    </AnimatePresence>
  )
}
