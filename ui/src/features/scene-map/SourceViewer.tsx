import { AnimatePresence, motion } from 'motion/react'
import { useTranslation } from 'react-i18next'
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
  const { t } = useTranslation(['architecture', 'common'])
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="scene-source"
          {...fadeSlide}
          role="dialog"
          aria-label={t('sourceTitle')}
        >
          <div className="scene-source__head">
            <span>docs/source/scenes — {path}.yaml</span>
            <button type="button" onClick={onClose} aria-label={t('common:actions.close')}>
              ×
            </button>
          </div>
          <pre className="docs-source">{raw}</pre>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
