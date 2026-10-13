import { useLayoutEffect } from 'react'
import { useLocation } from 'react-router-dom'

const positions = new Map<string, number>()
const storageKey = 'sai.docs.readingPositions'
let loaded = false

/** Reading position only; never document content or canonical state. */
export function useReadingContext() {
  const location = useLocation()
  useLayoutEffect(() => {
    const scroller = document.querySelector<HTMLElement>('[data-sai-scroll]')
    if (!scroller) return
    if (!loaded) {
      loaded = true
      try { for (const [key, value] of Object.entries(JSON.parse(sessionStorage.getItem(storageKey) || '{}'))) if (typeof value === 'number' && Number.isFinite(value)) positions.set(key, value) } catch { /* Ephemeral memory works without storage. */ }
    }
    const key = location.pathname + location.search
    const top = positions.get(key) || 0
    let pending = true
    const restore = () => {
      if (!pending) return
      if (location.hash) {
        let id: string
        try { id = decodeURIComponent(location.hash.slice(1)) } catch { return }
        const target = document.getElementById(id)
        if (!target) return
        target.scrollIntoView({ block: 'start', behavior: 'instant' })
      } else {
        if (top > scroller.scrollHeight - scroller.clientHeight + 1) return
        scroller.scrollTop = top
      }
      pending = false
      if (location.state?.docsFocus) {
        const target = location.hash ? document.getElementById(decodeURIComponent(location.hash.slice(1))) : document.querySelector<HTMLElement>('[data-reading-heading]')
        if (target) { target.setAttribute('tabindex', '-1'); target.focus({ preventScroll: true }) }
      }
    }
    const save = () => {
      if (pending) return
      positions.set(key, scroller.scrollTop)
      try { sessionStorage.setItem(storageKey, JSON.stringify(Object.fromEntries([...positions].slice(-40)))) } catch { /* Storage optional. */ }
    }
    const observer = new MutationObserver(restore)
    observer.observe(scroller, { childList: true, subtree: true })
    const resize = new ResizeObserver(restore)
    if (scroller.firstElementChild) resize.observe(scroller.firstElementChild)
    const frame = requestAnimationFrame(restore)
    scroller.addEventListener('scroll', save, { passive: true })
    // DOM replacement can clamp the outgoing page to zero before effect cleanup.
    // The last scroll event is already persisted; never overwrite it at cleanup.
    return () => { cancelAnimationFrame(frame); observer.disconnect(); resize.disconnect(); scroller.removeEventListener('scroll', save) }
  }, [location.pathname, location.search, location.hash, location.state])
}

