import { AnimatePresence, motion } from 'framer-motion'
import { ArrowUp, BookOpen, Database, Home, Settings } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import { runtimeChat, runtimeStatus } from '../../lib/runtimeApi'
import { LanguageSwitcher } from '../../i18n/LanguageSwitcher'
import { SaiCore } from './SaiCore'
import type { SaiCoreState } from './coreStateParams'

const REPLY_DISPLAY_MS = 9000
const REPLY_MAX_CHARS = 180
const PHASE_POLL_MS = 450

/** Real backend RuntimeState values, grouped into the phases we surface. */
const PHASES = [
  { key: 'understanding', states: ['RECEIVING', 'UNDERSTANDING'] },
  { key: 'routing', states: ['ROUTING'] },
  { key: 'model', states: ['WAITING_MODEL'] },
  { key: 'responding', states: ['RESPONDING', 'COMPLETED', 'DEGRADED'] },
] as const

function phaseIndexFor(runtimeState: string | null): number {
  if (!runtimeState) return 0
  const idx = PHASES.findIndex((p) => (p.states as readonly string[]).includes(runtimeState))
  return idx < 0 ? 0 : idx
}

const NAV = [
  { to: '/', icon: Home, key: 'home' },
  { to: '/knowledge', icon: Database, key: 'knowledge' },
  { to: '/docs', icon: BookOpen, key: 'docs' },
  { to: '/settings', icon: Settings, key: 'settings' },
] as const

function greetingKey(): 'morning' | 'afternoon' | 'evening' {
  const h = new Date().getHours()
  if (h >= 5 && h < 12) return 'morning'
  if (h >= 12 && h < 18) return 'afternoon'
  return 'evening'
}

export function SaiHome() {
  const { t, i18n } = useTranslation('home')
  const location = useLocation()
  const [state, setState] = useState<SaiCoreState>('idle')
  const [task, setTask] = useState('')
  const [reply, setReply] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [phase, setPhase] = useState(0)
  const [clock, setClock] = useState(() => new Date())
  const replyTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    const id = setInterval(() => setClock(new Date()), 30_000)
    return () => clearInterval(id)
  }, [])

  // While reasoning, mirror the backend's real RuntimeState — never a
  // fabricated progress animation, and never internal chain-of-thought.
  useEffect(() => {
    if (state !== 'reasoning') return
    let cancelled = false
    const id = setInterval(async () => {
      try {
        const status = await runtimeStatus()
        const runtimeState = typeof status.state === 'string' ? status.state : null
        if (!cancelled) setPhase(phaseIndexFor(runtimeState))
      } catch {
        // Backend unreachable — leave the phase where it is rather than guessing.
      }
    }, PHASE_POLL_MS)
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [state])

  useEffect(() => () => {
    if (replyTimer.current) clearTimeout(replyTimer.current)
  }, [])

  const submit = useCallback(async () => {
    const text = input.trim()
    if (!text || state === 'reasoning') return
    setInput('')
    setTask(text)
    setReply(null)
    setPhase(0)
    setState('reasoning')
    if (replyTimer.current) clearTimeout(replyTimer.current)

    try {
      const result = await runtimeChat(text)
      const r = result.response
      const raw = r.text || r.errors?.join('; ') || r.warnings?.join('; ') || ''
      setReply(raw.length > REPLY_MAX_CHARS ? `${raw.slice(0, REPLY_MAX_CHARS)}…` : raw)
    } catch {
      setReply(t('error.unreachable'))
    } finally {
      setState('idle')
      replyTimer.current = setTimeout(() => setReply(null), REPLY_DISPLAY_MS)
    }
  }, [input, state, t])

  const reasoning = state === 'reasoning'
  const headline = reasoning ? t('reasoning.title') : t(`greeting.${greetingKey()}`)
  const subline = reasoning ? task : reply || t('idle.line')

  return (
    <div className="sai-home">
      <nav className="sai-home__rail" aria-label={t('nav.label')}>
        {NAV.map(({ to, icon: Icon, key }) => {
          const active = location.pathname === to
          return (
            <Link
              key={key}
              to={to}
              className={`sai-home__rail-btn${active ? ' is-active' : ''}`}
              aria-label={t(`nav.${key}`)}
              aria-current={active ? 'page' : undefined}
              title={t(`nav.${key}`)}
            >
              <Icon size={17} strokeWidth={1.6} />
            </Link>
          )
        })}
      </nav>

      <div className="sai-home__body">
        <header className="sai-home__topbar">
          <span className="sai-home__brand">Sai</span>
          <div className="sai-home__topbar-right">
            <time className="sai-home__clock">
              {clock.toLocaleString(i18n.language, {
                weekday: 'short',
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit',
              })}
            </time>
            <LanguageSwitcher />
          </div>
        </header>

        <main className="sai-home__stage">
          <div className="sai-home__orb">
            <SaiCore state={state} className="sai-home__canvas" />
          </div>

          <div className="sai-home__text">
            <AnimatePresence mode="wait">
              <motion.h1
                key={headline}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.34, ease: [0.22, 1, 0.36, 1] }}
                className="sai-home__headline"
              >
                {headline}
              </motion.h1>
            </AnimatePresence>

            <AnimatePresence mode="wait">
              <motion.p
                key={subline}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.4, ease: [0.22, 1, 0.36, 1] }}
                className="sai-home__subline"
              >
                {subline}
              </motion.p>
            </AnimatePresence>
          </div>

          <AnimatePresence>
            {reasoning && (
              <motion.ul
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 4 }}
                transition={{ duration: 0.36, ease: [0.22, 1, 0.36, 1] }}
                className="sai-home__phases"
              >
                {PHASES.map((p, i) => (
                  <li
                    key={p.key}
                    className={`sai-home__phase${i < phase ? ' is-done' : ''}${i === phase ? ' is-active' : ''}`}
                  >
                    <span className="sai-home__phase-dot" aria-hidden />
                    {t(`phase.${p.key}`)}
                  </li>
                ))}
              </motion.ul>
            )}
          </AnimatePresence>

          {!reasoning && <p className="sai-home__quote">{t('idle.quote')}</p>}
        </main>

        <footer className="sai-home__composer">
          <div className="sai-home__composer-inner">
            <span className="sai-home__composer-mark" aria-hidden />
            <input
              className="sai-home__input"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                // Guard against IME composition (CJK input) confirming a
                // candidate via Enter instead of submitting.
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  void submit()
                }
              }}
              placeholder={t('input.placeholder')}
              disabled={reasoning}
              aria-label={t('input.placeholder')}
            />
            <button
              type="button"
              className="sai-home__send"
              onClick={() => void submit()}
              disabled={!input.trim() || reasoning}
              aria-label={t('input.send')}
            >
              <ArrowUp size={14} strokeWidth={2.4} />
            </button>
          </div>
        </footer>
      </div>
    </div>
  )
}
