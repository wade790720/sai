import { AnimatePresence, motion } from 'framer-motion'
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { SaiCore } from './SaiCore'
import type { SaiCoreState } from './coreStateParams'

/**
 * Sai's persistent presence (UI-HCI-001).
 *
 * Mounted exactly once for the lifetime of Home and never conditionally
 * rendered: every conversation mode moves and resizes this element instead of
 * unmounting it, so the WebGL context, the breathing phase and the eased state
 * parameters all survive a mode change. Sai does not live inside Chat.
 */
export function SaiPresence({
  state,
  attentive,
  showGreeting,
  circuit,
}: {
  state: SaiCoreState
  /** Composer focused — Sai steadies slightly. Never a bounce. */
  attentive: boolean
  showGreeting: boolean
  /** WORLD-UI-003: this turn's runtime circuit, grown from under the Core. */
  circuit?: ReactNode
}) {
  const { t } = useTranslation('home')

  const greeting = (() => {
    const h = new Date().getHours()
    if (h >= 5 && h < 12) return 'morning'
    if (h >= 12 && h < 18) return 'afternoon'
    return 'evening'
  })()

  return (
    <div className="sai-presence">
      <div className={`sai-presence__orb${attentive ? ' is-attentive' : ''}`}>
        <SaiCore state={state} className="sai-presence__canvas" />
      </div>

      <span className="sai-presence__state">{t(`state.${state}`)}</span>

      {circuit}

      <AnimatePresence initial={false}>
        {showGreeting && (
          <motion.div
            key="greeting"
            className="sai-presence__text"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}
          >
            <h1 className="sai-presence__headline">{t(`greeting.${greeting}`)}</h1>
            <p className="sai-presence__subline">{t('idle.line')}</p>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
