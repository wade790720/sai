import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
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
  concealed = false,
  statusLabel,
}: {
  state: SaiCoreState
  /** Composer focused — Sai steadies slightly. Never a bounce. */
  attentive: boolean
  showGreeting: boolean
  /** WORLD-UI-003: this turn's runtime circuit, grown from under the Core. */
  circuit?: ReactNode
  concealed?: boolean
  statusLabel?: string
}) {
  const { t } = useTranslation('home')
  const reduced = useReducedMotion()

  const greeting = (() => {
    const h = new Date().getHours()
    if (h >= 5 && h < 12) return 'morning'
    if (h >= 12 && h < 18) return 'afternoon'
    return 'evening'
  })()

  return (
    <div className="sai-presence" aria-hidden={concealed || undefined} inert={concealed}>
      <div className={`sai-presence__orb${attentive ? ' is-attentive' : ''}`}>
        <SaiCore state={state} attentive={attentive} enabled={!concealed} className="sai-presence__canvas" />
      </div>

      <span className="sai-presence__state" role="status" aria-live="polite">{statusLabel ?? t(`state.${state}`)}</span>

      {circuit}

      <AnimatePresence initial={false}>
        {showGreeting && (
          <motion.div
            key="greeting"
            className="sai-presence__text"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: reduced ? 0 : 0.2 }}
          >
            <h1 className="sai-presence__headline">{t('idle.invitation')}</h1>
            <p className="sai-presence__subline">{t('idle.line')}</p>
            <span className="sai-presence__greeting">{t(`greeting.${greeting}`)}</span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
