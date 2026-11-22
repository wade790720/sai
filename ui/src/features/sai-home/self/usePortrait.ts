import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { RuntimeHttpError, runtimePortrait, runtimeRefreshPortrait, type PortraitState } from '../../../lib/runtimeApi'
import { useToast } from '../../../components/Toast'

const POLL_MS = 1500

/**
 * Loads the portrait, asks Sai to write once when the tab opens with none, and polls while a write runs.
 * The view that lists the claims owns it, so the article and the claims under it read the same portrait.
 * `onChange`: the article changed (a write ended), so the claims under it may have changed too.
 */
export function usePortrait(onChange?: () => void) {
  const { t, i18n } = useTranslation('saiSelf')
  const toast = useToast()
  const [state, setState] = useState<PortraitState | null>(null)
  const [failed, setFailed] = useState(false)
  const opened = useRef(false)
  const wasRunning = useRef(false)

  const load = useCallback(async () => {
    try {
      const next = await runtimePortrait()
      setState(next)
      setFailed(false)
      if (wasRunning.current && !next.running) onChange?.()
      wasRunning.current = next.running
      return next
    } catch {
      setFailed(true)
      return null
    }
  }, [onChange])

  const refresh = useCallback(async (trigger: 'open' | 'button') => {
    try {
      const res = await runtimeRefreshPortrait(trigger, i18n.language)
      if (!res.started && trigger === 'button') toast(t(`portrait.reason.${res.reason ?? 'unchanged'}`))
    } catch (e) {
      const code = e instanceof RuntimeHttpError ? e.code : null
      if (trigger === 'button') toast(t(code === 'portrait_off' ? 'portrait.off' : code === 'no_model_available' ? 'portrait.noModel' : code === 'portrait_running' ? 'portrait.running' : 'portrait.failed'), 'error')
    }
    wasRunning.current = true
    await load()
  }, [i18n.language, load, t, toast])

  useEffect(() => {
    void load().then((s) => {
      if (s && !s.portrait && s.enabled && s.route && s.has_material && !s.running && !opened.current) {
        opened.current = true
        void refresh('open')
      }
    })
  }, [load, refresh])

  useEffect(() => {
    if (!state?.running) return
    const id = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(id)
  }, [state?.running, load])

  return { state, failed, load, refresh, setState }
}

export type PortraitHandle = ReturnType<typeof usePortrait>
