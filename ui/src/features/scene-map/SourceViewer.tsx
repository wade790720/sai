import { AnimatePresence, motion } from 'motion/react'
import { fadeSlide } from '../../design/motion'

export function SourceViewer({
  open,
  path,
  raw,
  onClose,
}: {
  open: boolean
  path: string
  raw: string
  onClose: () => void
}) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="scene-source" {...fadeSlide} role="dialog" aria-label="Scene source">
          <div className="scene-source__head">
            <span>docs/source/scenes — {path}.yaml</span>
            <button type="button" onClick={onClose} aria-label="Close source view">
              ×
            </button>
          </div>
          <pre className="docs-source">{raw}</pre>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
